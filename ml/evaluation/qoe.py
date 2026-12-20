"""Per-segment QoE scoring and full-session evaluation for GoStreamRL.

The QoE convention is the project's logarithmic variant: bitrate is expressed
in kbps, time in seconds, and logarithms are natural.  Each segment contributes
one score; segment duration is deliberately not a multiplier.  The online
single-step function and the full-session evaluator share exactly the same
formula, so a sequence of ``score_step`` calls adds up to the reported total.

The raw QoE is kept independent of any training-time reward clipping.  Exact
S02 playback times remain ``Fraction`` values until they are multiplied by the
stall penalty and converted once to float.
"""

from dataclasses import dataclass
from fractions import Fraction
import math

from ml.environments.playback import PlaybackResult, PlaybackStep

__all__ = ["QoEResult", "QoEStep", "evaluate_qoe", "score_step"]

_REFERENCE_KBPS = 300
_BITRATE_LEVELS_KBPS = (300, 750, 1200, 1850, 2850, 4300)
_BITRATE_LEVEL_SET = frozenset(_BITRATE_LEVELS_KBPS)
_STALL_PENALTY_PER_S = Fraction(133, 50)


@dataclass(frozen=True)
class QoEStep:
    """Finite float components of the QoE score for one segment."""

    quality: float
    switch_penalty: float
    stall_penalty: float
    raw_reward: float


@dataclass(frozen=True)
class QoEResult:
    """Full-session QoE summary, with an exact playback-derived stall ratio."""

    steps: tuple[QoEStep, ...]
    total_qoe: float
    mean_qoe: float
    switch_count: int
    rebuffer_ratio: Fraction


def _validate_bitrate(value: object, name: str) -> int:
    """Validate a nominal bitrate as one of the fixed integer levels."""
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value not in _BITRATE_LEVEL_SET
    ):
        raise ValueError(
            f"{name} must be one of the integer bitrate levels "
            f"{_BITRATE_LEVELS_KBPS}"
        )
    return value


def _to_exact_non_negative_seconds(value: object, name: str) -> Fraction:
    """Convert a time to an exact non-negative Fraction using S01 conventions."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Fraction)):
        raise ValueError(f"{name} must be an int, float, or Fraction, not bool")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    if isinstance(value, Fraction):
        exact = value
    elif isinstance(value, int):
        exact = Fraction(value)
    else:
        exact = Fraction(str(value))
    if exact < 0:
        raise ValueError(f"{name} must be non-negative")
    return exact


def _finite_float(value: object, name: str) -> float:
    """Require a finite float value."""
    if not isinstance(value, float) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite float")
    return value


def _quality(bitrate_kbps: int) -> float:
    """Return ``ln(R / 300)`` for a validated bitrate level."""
    return math.log(bitrate_kbps / _REFERENCE_KBPS)


def score_step(
    bitrate_kbps: int,
    stall_s: int | float | Fraction,
    *,
    previous_kbps: int | None = None,
) -> QoEStep:
    """Score one segment from its bitrate, stall time, and prior bitrate.

    The function is pure and uses no future information.  When
    ``previous_kbps`` is ``None`` there is no switch penalty, but a positive
    ``stall_s`` is still penalised.  The stall penalty is computed from the
    exact rational time before a single conversion to float.  A positive exact
    stall whose converted penalty rounds to zero is rejected rather than
    silently losing the penalty; a genuinely zero stall remains valid.

    Args:
        bitrate_kbps: Current nominal bitrate, one of the six fixed levels.
        stall_s: Rebuffering seconds for this segment, non-negative int, finite
            float, or Fraction.
        previous_kbps: Prior nominal bitrate, or ``None`` for the first
            segment.

    Returns:
        A frozen ``QoEStep`` whose four fields are finite floats.

    Raises:
        ValueError: If a bitrate is not a valid integer level, a stall time is
            invalid, a positive exact stall rounds to a zero float penalty, or
            a result cannot be represented as a finite float.
    """
    current = _validate_bitrate(bitrate_kbps, "bitrate_kbps")
    previous = (
        None
        if previous_kbps is None
        else _validate_bitrate(previous_kbps, "previous_kbps")
    )
    stall_exact = _to_exact_non_negative_seconds(stall_s, "stall_s")

    try:
        stall_penalty = float(_STALL_PENALTY_PER_S * stall_exact)
    except (OverflowError, ValueError) as exc:
        raise ValueError(
            "stall_s is too large to produce a finite float penalty"
        ) from exc
    _finite_float(stall_penalty, "stall_penalty")
    if stall_exact > 0 and stall_penalty == 0.0:
        raise ValueError(
            "positive stall_s is too small to produce a nonzero float penalty"
        )

    quality = _quality(current)
    if previous is None:
        switch_penalty = 0.0
    else:
        switch_penalty = abs(quality - _quality(previous))

    raw_reward = quality - switch_penalty - stall_penalty
    _finite_float(quality, "quality")
    _finite_float(switch_penalty, "switch_penalty")
    _finite_float(raw_reward, "raw_reward")
    return QoEStep(
        quality=quality,
        switch_penalty=switch_penalty,
        stall_penalty=stall_penalty,
        raw_reward=raw_reward,
    )


def _require_non_negative_fraction(value: object, name: str) -> Fraction:
    """Require an exact non-negative Fraction, without float coercion."""
    if type(value) is not Fraction:
        raise ValueError(f"{name} must be a Fraction")
    if value < 0:
        raise ValueError(f"{name} must be non-negative")
    return value


def evaluate_qoe(
    playback: PlaybackResult,
    bitrates_kbps: list[int] | tuple[int, ...],
) -> QoEResult:
    """Evaluate a complete S02 playback session with the online QoE formula.

    The evaluator validates the playback summary it relies on, then calls
    :func:`score_step` once per segment.  It does not infer bitrate from segment
    size or throughput, does not mutate its inputs, and keeps the rebuffer ratio
    as an exact ``Fraction``.

    Args:
        playback: Complete S02 ``PlaybackResult``.  Exhausted traces do not
            produce one and therefore cannot be scored.
        bitrates_kbps: List or tuple of nominal integer bitrates, in segment
            order and with the same length as ``playback.steps``.

    Returns:
        A frozen ``QoEResult`` with per-step scores, raw total and mean, switch
        count, and exact rebuffer ratio.

    Raises:
        ValueError: If the playback summary, bitrate list, or a derived value
            violates the S03 contract or leaves the finite float domain.
    """
    if type(playback) is not PlaybackResult:
        raise ValueError("playback must be a PlaybackResult")
    steps = playback.steps
    if type(steps) is not tuple or len(steps) == 0:
        raise ValueError("playback.steps must be a non-empty tuple")
    for index, step in enumerate(steps):
        if type(step) is not PlaybackStep:
            raise ValueError(f"playback.steps[{index}] must be a PlaybackStep")

    if not isinstance(bitrates_kbps, (list, tuple)):
        raise ValueError("bitrates_kbps must be a list or tuple")
    bitrates = list(bitrates_kbps)
    if len(bitrates) != len(steps):
        raise ValueError("bitrates_kbps length must match playback.steps")
    for index, bitrate in enumerate(bitrates):
        _validate_bitrate(bitrate, f"bitrates_kbps[{index}]")

    stalls: list[Fraction] = []
    for index, step in enumerate(steps):
        stall = _require_non_negative_fraction(
            step.stall_s, f"playback.steps[{index}].stall_s"
        )
        stalls.append(stall)
    if stalls[0] != 0:
        raise ValueError("the first playback step must have zero stall_s")

    rebuffer_s = _require_non_negative_fraction(
        playback.rebuffer_s, "playback.rebuffer_s"
    )
    startup_s = _require_non_negative_fraction(
        playback.startup_s, "playback.startup_s"
    )
    end_s = _require_non_negative_fraction(playback.end_s, "playback.end_s")
    first_request_s = _require_non_negative_fraction(
        steps[0].request_s, "playback.steps[0].request_s"
    )

    if type(playback.stall_count) is not int:
        raise ValueError("playback.stall_count must be an int")
    if sum(stalls, Fraction(0)) != rebuffer_s:
        raise ValueError("playback.rebuffer_s does not match the step stalls")
    positive_stalls = sum(1 for stall in stalls if stall > 0)
    if positive_stalls != playback.stall_count:
        raise ValueError("playback.stall_count does not match positive step stalls")

    playback_duration_s = end_s - first_request_s - startup_s
    if playback_duration_s <= 0:
        raise ValueError("playback duration denominator must be positive")
    rebuffer_ratio = rebuffer_s / playback_duration_s
    if not 0 <= rebuffer_ratio < 1:
        raise ValueError("rebuffer_ratio must be in [0, 1)")

    scores = tuple(
        score_step(
            bitrates[index],
            stalls[index],
            previous_kbps=bitrates[index - 1] if index else None,
        )
        for index in range(len(steps))
    )

    try:
        total_qoe = math.fsum(step.raw_reward for step in scores)
    except (OverflowError, ValueError) as exc:
        raise ValueError("total_qoe is outside the finite float domain") from exc
    _finite_float(total_qoe, "total_qoe")
    mean_qoe = total_qoe / len(scores)
    _finite_float(mean_qoe, "mean_qoe")

    switch_count = sum(
        1 for previous, current in zip(bitrates, bitrates[1:]) if previous != current
    )
    return QoEResult(
        steps=scores,
        total_qoe=total_qoe,
        mean_qoe=mean_qoe,
        switch_count=switch_count,
        rebuffer_ratio=rebuffer_ratio,
    )
