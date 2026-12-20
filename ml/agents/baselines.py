"""Deterministic ABR policies using only S04 decision-time observations."""

from bisect import bisect_right
from collections import deque
from fractions import Fraction
import math

from ml.environments.abr import BITRATES_KBPS, Observation

__all__ = ["FixedPolicy", "ThroughputPolicy", "LinearBufferPolicy"]


def _argument(value: int | float | Fraction, name: str) -> Fraction:
    if isinstance(value, float) and math.isfinite(value):
        return Fraction(str(value))
    if isinstance(value, (int, Fraction)) and not isinstance(value, bool):
        return Fraction(value)
    raise ValueError(f"{name} must be a finite int, float or Fraction")


def _action(budget_kbps: Fraction) -> int:
    return max(0, bisect_right(BITRATES_KBPS, budget_kbps) - 1)


def _check_observation(observation: Observation) -> None:
    if not isinstance(observation, Observation):
        raise ValueError("expected a non-terminal S04 Observation")


class FixedPolicy:
    """Always use a single representation index, including at startup."""

    def __init__(self, action: int = 0):
        if type(action) is not int or not 0 <= action < len(BITRATES_KBPS):
            raise ValueError("action must be an integer representation index")
        self._action = action

    def reset(self) -> None:
        """No history to clear."""

    def select_action(self, observation: Observation) -> int:
        _check_observation(observation)
        return self._action


class ThroughputPolicy:
    """Apply a safety factor to the harmonic mean of recent measured Mbps."""

    def __init__(
        self, *, window: int = 5, safety: int | float | Fraction = Fraction(4, 5)
    ):
        if type(window) is not int or window <= 0:
            raise ValueError("window must be a positive integer")
        self._safety = _argument(safety, "safety")
        if not 0 < self._safety <= 1:
            raise ValueError("safety must be in (0, 1]")
        self._window = window
        self._reciprocals: deque[Fraction] = deque()
        self.reset()

    def reset(self) -> None:
        """Start a new episode with no prior network measurements."""
        self._reciprocals.clear()
        self._last: Observation | None = None
        self._choice = 0

    def select_action(self, observation: Observation) -> int:
        _check_observation(observation)
        index = observation.segment_index
        sample = observation.last_throughput_mbps
        if type(index) is not int or index < 0:
            raise ValueError("invalid segment_index")
        if sample is not None and (not isinstance(sample, Fraction) or sample <= 0):
            raise ValueError("expected a positive Fraction in Mbps or None")
        if self._last is None:
            if index != 0 or sample is not None:
                raise ValueError("first observation must start at zero without a sample")
        elif observation == self._last:
            return self._choice
        elif index != self._last.segment_index + 1:
            raise ValueError("expected consecutive observations, reset before a new episode")

        # Zero-byte transfers have no measurement and do not age out past samples.
        if sample is not None:
            if len(self._reciprocals) == self._window:
                self._reciprocals.popleft()
            self._reciprocals.append(1 / sample)
            mean_mbps = len(self._reciprocals) / sum(self._reciprocals)
            self._choice = _action(1000 * self._safety * mean_mbps)
        self._last = observation
        return self._choice


class LinearBufferPolicy:
    """Interpolate a bitrate budget between two fixed buffer levels in seconds."""

    def __init__(
        self, *, low_s: int | float | Fraction = 5, high_s: int | float | Fraction = 20
    ):
        self._low = _argument(low_s, "low_s")
        self._high = _argument(high_s, "high_s")
        if not 0 <= self._low < self._high:
            raise ValueError("expected 0 <= low_s < high_s")

    def reset(self) -> None:
        """No history to clear."""

    def select_action(self, observation: Observation) -> int:
        _check_observation(observation)
        buffer_s = observation.buffer_s
        if not isinstance(buffer_s, Fraction) or buffer_s < 0:
            raise ValueError("buffer_s must be a non-negative Fraction")
        if buffer_s <= self._low:
            return 0
        if buffer_s >= self._high:
            return len(BITRATES_KBPS) - 1
        position = (buffer_s - self._low) / (self._high - self._low)
        return _action(BITRATES_KBPS[0] + position * (BITRATES_KBPS[-1] - BITRATES_KBPS[0]))
