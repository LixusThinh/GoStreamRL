"""Stepwise VOD simulation. Pass only Observation to a bitrate policy."""

from dataclasses import dataclass
from fractions import Fraction
import math

from ml.evaluation.qoe import QoEResult, QoEStep, evaluate_qoe, score_step
from ml.training.reward import training_reward
from .playback import PlaybackResult, PlaybackStep
from .trace_clock import TraceExhausted, finish_time_exact_s

BITRATES_KBPS = (300, 750, 1200, 1850, 2850, 4300)
_ZERO = Fraction(0)


@dataclass(frozen=True, slots=True)
class Observation:
    """Manifest timing and measurements available before making a choice."""

    segment_index: int
    remaining_segments: int
    duration_s: Fraction
    buffer_s: Fraction
    previous_kbps: int | None
    last_size_bytes: int | None
    last_download_s: Fraction | None
    last_throughput_mbps: Fraction | None
    last_stall_s: Fraction | None


@dataclass(frozen=True, slots=True)
class StepResult:
    observation: Observation | None
    playback: PlaybackStep
    qoe: QoEStep
    reward: float
    done: bool


@dataclass(frozen=True, slots=True)
class EpisodeResult:
    bitrates_kbps: tuple[int, ...]
    playback: PlaybackResult
    qoe: QoEResult


def _seconds(value, name: str) -> Fraction:
    if isinstance(value, float) and math.isfinite(value):
        value = Fraction(str(value))
    if isinstance(value, bool) or not isinstance(value, (int, Fraction)) or value <= 0:
        raise ValueError(f"{name} must be a positive finite duration")
    return Fraction(value)


def _snapshot(segments, capacity_s: Fraction) -> tuple[tuple[tuple[int, ...], Fraction], ...]:
    if not isinstance(segments, (list, tuple)) or not segments:
        raise ValueError("expected a non-empty segment list or tuple")
    rows = []
    for index, row in enumerate(segments):
        if not isinstance(row, (list, tuple)) or len(row) != 2:
            raise ValueError(f"segments[{index}] must be (sizes_bytes, duration_s)")
        sizes, duration = row
        if not isinstance(sizes, (list, tuple)) or len(sizes) != len(BITRATES_KBPS):
            raise ValueError(f"segments[{index}] must have six sizes")
        if any(isinstance(n, bool) or not isinstance(n, int) or n < 0 for n in sizes):
            raise ValueError(f"segments[{index}] sizes must be non-negative integers")
        duration_s = _seconds(duration, f"segments[{index}] duration_s")
        if duration_s > capacity_s:
            raise ValueError(f"segments[{index}] exceeds buffer capacity")
        rows.append((tuple(sizes), duration_s))
    return tuple(rows)


class ABREnvironment:
    """One fixed trace, video and offset, replayable with different actions."""

    def __init__(self, rates_mbps, segments, *, start_s=0, capacity_s=30, clip_abs=None):
        # A zero-byte request validates the full S01 trace and normalizes the offset.
        self._start = finish_time_exact_s(rates_mbps, start_s, 0)
        self._rates = tuple(rates_mbps)
        self._capacity = _seconds(capacity_s, "capacity_s")
        self._segments = _snapshot(segments, self._capacity)
        training_reward(0, clip_abs=clip_abs)
        self._clip_abs = clip_abs
        self.reset()

    @property
    def observation(self) -> Observation | None:
        return self._observation

    def reset(self) -> Observation:
        """Return to the original offset, discarding all previous decisions."""
        self._steps: list[PlaybackStep] = []
        self._bitrates: list[int] = []
        self._observation = Observation(
            0, len(self._segments), self._segments[0][1], _ZERO,
            None, None, None, None, None,
        )
        return self._observation

    def step(self, action: int) -> StepResult:
        """Download one chosen representation. A failed step leaves no history."""
        obs = self._observation
        if obs is None:
            raise RuntimeError("episode complete, call reset() before step()")
        if (
            isinstance(action, bool)
            or not isinstance(action, int)
            or not 0 <= action < len(BITRATES_KBPS)
        ):
            raise ValueError("action must be an integer index from 0 to 5")

        index = obs.segment_index
        bitrate = BITRATES_KBPS[action]
        sizes, duration = self._segments[index]
        size = sizes[action]
        now = self._steps[-1].finish_s if self._steps else self._start

        # Reserve room for the entire segment while playback continues.
        wait = max(_ZERO, obs.buffer_s + duration - self._capacity)
        request = now + wait
        if request > len(self._rates):
            raise TraceExhausted("trace ended during buffer wait")
        finish = finish_time_exact_s(self._rates, request, size)
        download = finish - request
        balance = obs.buffer_s - wait - download
        buffer = max(_ZERO, balance) + duration
        stall = max(_ZERO, -balance) if index else _ZERO
        playback = PlaybackStep(wait, request, finish, buffer, stall)
        qoe = score_step(bitrate, stall, previous_kbps=obs.previous_kbps)
        reward = training_reward(qoe.raw_reward, clip_abs=self._clip_abs)

        following = None
        if obs.remaining_segments > 1:
            throughput = size / (125_000 * download) if download else None
            following = Observation(
                index + 1, obs.remaining_segments - 1, self._segments[index + 1][1],
                buffer, bitrate, size, download, throughput, stall,
            )

        # Commit only after both network simulation and scoring have succeeded.
        self._steps.append(playback)
        self._bitrates.append(bitrate)
        self._observation = following
        return StepResult(following, playback, qoe, reward, following is None)

    def result(self) -> EpisodeResult:
        """Summarize a completed episode using raw scores, including final drain."""
        if self._observation is not None:
            raise RuntimeError("episode incomplete")
        steps = tuple(self._steps)
        bitrates = tuple(self._bitrates)
        playback = PlaybackResult(
            steps=steps,
            startup_s=steps[0].finish_s - self._start,
            rebuffer_s=sum((s.stall_s for s in steps), _ZERO),
            stall_count=sum(s.stall_s > 0 for s in steps),
            wait_s=sum((s.wait_s for s in steps), _ZERO),
            end_s=steps[-1].finish_s + steps[-1].buffer_s,
        )
        return EpisodeResult(bitrates, playback, evaluate_qoe(playback, bitrates))
