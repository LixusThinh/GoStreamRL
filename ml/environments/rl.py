"""RL adapter around S04 ``ABREnvironment`` using Python 3.11 stdlib only.

This module exposes :class:`RLABREnvironment`, :class:`RLStep`,
:func:`encode_state`, and :data:`ACTIONS_KBPS` for training and evaluating RL
agents over fixed VOD ABR episodes without modifying S04.

State v1 (11 unclipped ``float`` values, derived strictly from S04
:class:`~ml.environments.abr.Observation` and buffer ``capacity_s`` — never
reading future trace samples, unselected representation sizes, or future
segment durations):

    0. ``remaining_segments / (segment_index + remaining_segments)``
    1. ``buffer_s / capacity_s``
    2. ``duration_s / capacity_s``
    3. ``previous_kbps / 4300`` (``0.0`` when ``None``)
    4. ``last_size_bytes / 2150000`` (``0.0`` when ``None``)
    5. ``last_download_s / 4`` (``0.0`` when ``None``)
    6. ``last_throughput_mbps / 4.3`` (``0.0`` when ``None``)
    7. ``last_stall_s / 4`` (``0.0`` when ``None``)
    8. ``1.0`` if ``previous_kbps is not None`` else ``0.0``
    9. ``1.0`` if ``last_throughput_mbps is not None`` else ``0.0``
    10. ``1.0`` if ``last_download_s is not None`` else ``0.0``

Missing optional measurements (``None``) map to ``0.0`` with their presence
flag set to ``0.0``.  Explicit zero measurements (such as ``last_download_s == 0``
and ``last_size_bytes == 0`` after a zero-byte segment) remain present
(flag ``1.0``), while ``last_throughput_mbps`` is ``None`` (flag ``0.0``).
State features are never clipped.

Episode endings distinguish normal completion from trace exhaustion:

* Normal completion sets ``terminated=True, truncated=False, state=None`` and
  enables :meth:`RLABREnvironment.result` to return the raw S04
  :class:`~ml.environments.abr.EpisodeResult`.
* :class:`~ml.environments.trace_clock.TraceExhausted` (during download or
  active buffer wait) is caught and reported as
  ``RLStep(state=None, reward=None, raw_qoe=None, terminated=False,
  truncated=True, segment_index=attempted_index)``.  No synthetic transition,
  retry, extra penalty, or partial-episode QoE is produced.
* Both endings close the episode and lock :meth:`RLABREnvironment.step` with
  :class:`RuntimeError` until :meth:`RLABREnvironment.reset`.
"""

from dataclasses import dataclass
from fractions import Fraction
import math

from ml.environments.abr import (
    ABREnvironment,
    BITRATES_KBPS,
    EpisodeResult,
    Observation,
)
from ml.environments.trace_clock import TraceExhausted

__all__ = [
    "ACTIONS_KBPS",
    "RLABREnvironment",
    "RLStep",
    "STATE_DIM",
    "STATE_FEATURES",
    "encode_state",
]

ACTIONS_KBPS = BITRATES_KBPS
STATE_DIM = 11
STATE_FEATURES = (
    "remaining_fraction",
    "buffer_fraction",
    "duration_fraction",
    "previous_kbps_scaled",
    "last_size_bytes_scaled",
    "last_download_s_scaled",
    "last_throughput_mbps_scaled",
    "last_stall_s_scaled",
    "has_previous_kbps",
    "has_last_throughput",
    "has_last_download",
)

_PREVIOUS_KBPS_SCALE = 4300
_SIZE_BYTES_SCALE = 2_150_000
_TIME_SCALE_S = 4
_THROUGHPUT_SCALE_MBPS = Fraction(43, 10)


@dataclass(frozen=True, slots=True)
class RLStep:
    """Outcome of one RL step on :class:`RLABREnvironment`.

    Attributes:
        state: Next 11-float State v1 vector, or ``None`` once the episode has
            closed (either ``terminated`` or ``truncated``).
        reward: Per-step training reward from S04 (clipped only when
            ``clip_abs`` is configured), or ``None`` on truncation.
        raw_qoe: Unclipped per-segment QoE (``qoe.raw_reward`` from S04), or
            ``None`` on truncation.
        terminated: ``True`` iff the final segment completed normally.
        truncated: ``True`` iff ``TraceExhausted`` interrupted the attempted
            segment (during active wait or download).
        segment_index: Zero-based index of the segment just attempted.
    """

    state: tuple[float, ...] | None
    reward: float | None
    raw_qoe: float | None
    terminated: bool
    truncated: bool
    segment_index: int


def _positive_fraction(value: object, name: str) -> Fraction:
    """Validate a positive finite duration using S01/S04 decimal conventions."""
    if isinstance(value, float) and math.isfinite(value):
        value = Fraction(str(value))
    if isinstance(value, bool) or not isinstance(value, (int, Fraction)) or value <= 0:
        raise ValueError(f"{name} must be a positive finite duration")
    return Fraction(value)


def _to_finite_float(value: Fraction, name: str) -> float:
    """Convert an exact rational value once to a finite float without clipping."""
    try:
        result = float(value)
    except (OverflowError, ValueError) as exc:
        raise ValueError(f"{name} cannot be represented as a finite float") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


def encode_state(
    observation: Observation,
    capacity_s: int | float | Fraction,
) -> tuple[float, ...]:
    """Encode an S04 ``Observation`` and buffer ``capacity_s`` into State v1.

    Uses only the fields of ``observation`` and ``capacity_s``; never accesses
    future trace samples or future manifest rows.  Exact ``Fraction`` scaling
    is performed before a single conversion to ``float``, and no state feature
    is clipped.

    Feature order (11 floats):
        0. ``remaining_segments / (segment_index + remaining_segments)``
        1. ``buffer_s / capacity_s``
        2. ``duration_s / capacity_s``
        3. ``previous_kbps / 4300`` (``0.0`` if ``None``)
        4. ``last_size_bytes / 2150000`` (``0.0`` if ``None``)
        5. ``last_download_s / 4`` (``0.0`` if ``None``)
        6. ``last_throughput_mbps / 4.3`` (``0.0`` if ``None``)
        7. ``last_stall_s / 4`` (``0.0`` if ``None``)
        8. ``1.0`` if ``previous_kbps is not None`` else ``0.0``
        9. ``1.0`` if ``last_throughput_mbps is not None`` else ``0.0``
        10. ``1.0`` if ``last_download_s is not None`` else ``0.0``
    """
    if not isinstance(observation, Observation):
        raise ValueError("observation must be an Observation")
    capacity = _positive_fraction(capacity_s, "capacity_s")
    total_segments = observation.segment_index + observation.remaining_segments
    if total_segments <= 0:
        raise ValueError("segment_index + remaining_segments must be positive")

    remaining_frac = _to_finite_float(
        Fraction(observation.remaining_segments, total_segments),
        "remaining_fraction",
    )
    buffer_frac = _to_finite_float(observation.buffer_s / capacity, "buffer_fraction")
    duration_frac = _to_finite_float(
        observation.duration_s / capacity, "duration_fraction"
    )

    has_previous = observation.previous_kbps is not None
    previous_scaled = (
        _to_finite_float(
            Fraction(observation.previous_kbps, _PREVIOUS_KBPS_SCALE),
            "previous_kbps_scaled",
        )
        if has_previous
        else 0.0
    )

    size_scaled = (
        _to_finite_float(
            Fraction(observation.last_size_bytes, _SIZE_BYTES_SCALE),
            "last_size_bytes_scaled",
        )
        if observation.last_size_bytes is not None
        else 0.0
    )

    has_download = observation.last_download_s is not None
    download_scaled = (
        _to_finite_float(
            observation.last_download_s / _TIME_SCALE_S,
            "last_download_s_scaled",
        )
        if has_download
        else 0.0
    )

    has_throughput = observation.last_throughput_mbps is not None
    throughput_scaled = (
        _to_finite_float(
            observation.last_throughput_mbps / _THROUGHPUT_SCALE_MBPS,
            "last_throughput_mbps_scaled",
        )
        if has_throughput
        else 0.0
    )

    stall_scaled = (
        _to_finite_float(
            observation.last_stall_s / _TIME_SCALE_S,
            "last_stall_s_scaled",
        )
        if observation.last_stall_s is not None
        else 0.0
    )

    return (
        remaining_frac,
        buffer_frac,
        duration_frac,
        previous_scaled,
        size_scaled,
        download_scaled,
        throughput_scaled,
        stall_scaled,
        1.0 if has_previous else 0.0,
        1.0 if has_throughput else 0.0,
        1.0 if has_download else 0.0,
    )


class RLABREnvironment:
    """RL-facing wrapper around :class:`~ml.environments.abr.ABREnvironment`.

    Accepts the exact constructor signature and validation rules of S04 and is
    ready for immediate stepping without calling :meth:`reset`.  Action indices
    ``0..5`` map to :data:`ACTIONS_KBPS` (identical to ``BITRATES_KBPS``).
    """

    def __init__(
        self,
        rates_mbps,
        segments,
        *,
        start_s=0,
        capacity_s=30,
        clip_abs=None,
    ) -> None:
        self._env = ABREnvironment(
            rates_mbps,
            segments,
            start_s=start_s,
            capacity_s=capacity_s,
            clip_abs=clip_abs,
        )
        self._capacity_s = _positive_fraction(capacity_s, "capacity_s")
        self._terminated = False
        self._truncated = False
        obs = self._env.observation
        assert obs is not None
        self._state: tuple[float, ...] | None = encode_state(obs, self._capacity_s)

    @property
    def state(self) -> tuple[float, ...] | None:
        """Current 11-float State v1 vector, or ``None`` when the episode is closed."""
        return self._state

    def reset(self) -> tuple[float, ...]:
        """Reset to the configured offset and return the initial State v1 tuple."""
        obs = self._env.reset()
        self._terminated = False
        self._truncated = False
        self._state = encode_state(obs, self._capacity_s)
        return self._state

    def step(self, action: int) -> RLStep:
        """Execute one representation choice ``0..5`` and return an :class:`RLStep`.

        Only :class:`~ml.environments.trace_clock.TraceExhausted` is converted
        into a truncated step (``state=None, reward=None, raw_qoe=None,
        terminated=False, truncated=True``).  Invalid actions and other S04
        errors propagate unchanged without altering :attr:`state`.  Once closed
        by termination or truncation, further calls raise :class:`RuntimeError`
        until :meth:`reset`.
        """
        if self._state is None:
            raise RuntimeError("episode ended, call reset() before step()")
        obs = self._env.observation
        if obs is None:
            raise RuntimeError("episode ended, call reset() before step()")
        segment_index = obs.segment_index

        try:
            step_result = self._env.step(action)
        except TraceExhausted:
            self._state = None
            self._terminated = False
            self._truncated = True
            return RLStep(
                state=None,
                reward=None,
                raw_qoe=None,
                terminated=False,
                truncated=True,
                segment_index=segment_index,
            )

        if step_result.done:
            next_state = None
            self._state = None
            self._terminated = True
            self._truncated = False
        else:
            assert step_result.observation is not None
            next_state = encode_state(step_result.observation, self._capacity_s)
            self._state = next_state
            self._terminated = False
            self._truncated = False

        return RLStep(
            state=next_state,
            reward=step_result.reward,
            raw_qoe=step_result.qoe.raw_reward,
            terminated=step_result.done,
            truncated=False,
            segment_index=segment_index,
        )

    def result(self) -> EpisodeResult:
        """Return the raw S04 :class:`EpisodeResult` only after normal completion.

        Raises :class:`RuntimeError` while the episode is still active or after
        it ended via truncation.
        """
        if not self._terminated:
            raise RuntimeError("episode incomplete")
        return self._env.result()
