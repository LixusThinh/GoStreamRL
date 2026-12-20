"""VOD playback buffer dynamics for the GoStreamRL simulator.

The simulator downloads selected segments sequentially from a network trace,
plays video at 1x, and actively waits before a download when the buffer would
otherwise overflow. Network time and playback time both advance during active
waits. All times and buffer levels are exact ``Fraction`` values obtained from
S01's :func:`finish_time_exact_s`; no intermediate value is rounded to float.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
import math

from .trace_clock import TraceExhausted, finish_time_exact_s

__all__ = ["PlaybackResult", "PlaybackStep", "simulate_playback"]


@dataclass(frozen=True)
class PlaybackStep:
    """Exact timeline values for one segment download."""

    wait_s: Fraction
    request_s: Fraction
    finish_s: Fraction
    buffer_s: Fraction
    stall_s: Fraction


@dataclass(frozen=True)
class PlaybackResult:
    """Exact summary of a complete simulated playback session."""

    steps: tuple[PlaybackStep, ...]
    startup_s: Fraction
    rebuffer_s: Fraction
    stall_count: int
    wait_s: Fraction
    end_s: Fraction


def _to_exact_fraction(value: object, name: str) -> Fraction:
    """Validate an int/float/Fraction time or capacity using S01 conventions."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Fraction)):
        raise ValueError(f"{name} must be an int, float, or Fraction, not bool")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value)
    return Fraction(str(value))


def _to_positive_fraction(value: object, name: str) -> Fraction:
    """Validate a strictly positive duration or capacity."""
    result = _to_exact_fraction(value, name)
    if result <= 0:
        raise ValueError(f"{name} must be positive")
    return result


def _validate_segments(
    segments: object, capacity_s: Fraction
) -> list[tuple[int, Fraction]]:
    """Validate the entire segment list before any simulation occurs."""
    if not isinstance(segments, (list, tuple)) or len(segments) == 0:
        raise ValueError("segments must be a non-empty list or tuple")
    normalized: list[tuple[int, Fraction]] = []
    for index, segment in enumerate(segments):
        if not isinstance(segment, (list, tuple)) or len(segment) != 2:
            raise ValueError(
                f"segments[{index}] must be a list or tuple of exactly two values"
            )
        size_bytes, duration_raw = segment
        if isinstance(size_bytes, bool) or not isinstance(size_bytes, int):
            raise ValueError(f"segments[{index}][0] must be an int, not bool")
        if size_bytes < 0:
            raise ValueError(f"segments[{index}][0] must be non-negative")
        duration_s = _to_positive_fraction(
            duration_raw, f"segments[{index}][1]"
        )
        if duration_s > capacity_s:
            raise ValueError(
                f"segments[{index}][1] must not exceed capacity_s"
            )
        normalized.append((size_bytes, duration_s))
    return normalized


def simulate_playback(
    rates_mbps: Sequence[float],
    segments: Sequence[tuple[int, int | float | Fraction]],
    *,
    start_s: int | float | Fraction = 0,
    capacity_s: int | float | Fraction = 30,
) -> PlaybackResult:
    """Simulate sequential VOD segment playback over a network trace.

    The network trace ``rates_mbps`` and initial ``start_s`` follow the S01
    clock contract. Each segment is ``(size_bytes, duration_s)`` and playback
    speed is 1x. A segment's duration must be positive and at most
    ``capacity_s``. Segment list/tuple shape and all numeric inputs are
    validated before any download is simulated.

    When the next segment would exceed the buffer capacity, the simulator
    waits just long enough for playback to free space before requesting it.
    While waiting, playback and the network clock both advance. The first
    segment's transfer time is recorded as startup delay; later transfer time
    beyond the available buffer is rebuffering stall. Once all segments have
    been downloaded, remaining buffered video plays to completion even if that
    extends beyond the trace.

    Args:
        rates_mbps: Non-empty list or tuple of non-negative finite sample
            rates in Mbps, following S01's decimal convention for floats.
        segments: Non-empty list or tuple of ``(size_bytes, duration_s)``
            pairs. ``size_bytes`` is a non-negative int; ``duration_s`` is a
            positive int, float, or Fraction not exceeding ``capacity_s``.
        start_s: Initial absolute time in ``[0, len(rates_mbps)]`` as int,
            float, or Fraction.
        capacity_s: Positive buffer capacity in seconds as int, float, or
            Fraction.

    Returns:
        A frozen ``PlaybackResult`` with exact ``Fraction`` times and buffers.

    Raises:
        ValueError: If any input violates the contract. All inputs are
            validated before simulation, including the last segment.
        TraceExhausted: If the trace ends before a requested download finishes,
            or if waiting before a request advances past the end of the trace.
    """
    if not isinstance(rates_mbps, (list, tuple)):
        raise ValueError("rates_mbps must be a non-empty list or tuple")
    rates = tuple(rates_mbps)
    start = finish_time_exact_s(rates, start_s, 0)
    capacity = _to_positive_fraction(capacity_s, "capacity_s")
    validated_segments = _validate_segments(segments, capacity)

    zero = Fraction(0)
    time_s = start
    buffer_s = zero
    steps: list[PlaybackStep] = []
    startup_s = zero
    rebuffer_s = zero
    stall_count = 0
    total_wait_s = zero
    trace_end_s = len(rates)

    for index, (size_bytes, duration_s) in enumerate(validated_segments):
        wait_s = buffer_s + duration_s - capacity
        if wait_s < zero:
            wait_s = zero
        available_buffer_s = buffer_s - wait_s
        request_s = time_s + wait_s

        if request_s > trace_end_s:
            raise TraceExhausted(
                f"trace ended at {trace_end_s} s before the requested size completed"
            )
        finish_s = finish_time_exact_s(rates, request_s, size_bytes)
        download_s = finish_s - request_s

        if index == 0:
            startup_s = download_s
            stall_s = zero
        else:
            stall_s = download_s - available_buffer_s
            if stall_s < zero:
                stall_s = zero

        remaining_buffer_s = available_buffer_s - download_s
        if remaining_buffer_s < zero:
            remaining_buffer_s = zero
        after_download_buffer_s = remaining_buffer_s + duration_s

        steps.append(
            PlaybackStep(
                wait_s=wait_s,
                request_s=request_s,
                finish_s=finish_s,
                buffer_s=after_download_buffer_s,
                stall_s=stall_s,
            )
        )
        total_wait_s += wait_s
        rebuffer_s += stall_s
        if stall_s > zero:
            stall_count += 1
        time_s = finish_s
        buffer_s = after_download_buffer_s

    return PlaybackResult(
        steps=tuple(steps),
        startup_s=startup_s,
        rebuffer_s=rebuffer_s,
        stall_count=stall_count,
        wait_s=total_wait_s,
        end_s=time_s + buffer_s,
    )
