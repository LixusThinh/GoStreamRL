"""Network trace clock for the simulated ABR streaming environment.

A trace sample ``rates_mbps[i]`` is a constant throughput in Mbps over the
interval ``[i, i + 1)`` seconds, where 1 Mbps is 125000 bytes per second.

``finish_time_exact_s`` integrates the trace with exact rational arithmetic and
returns a ``Fraction``. Use it to chain segment downloads: it accepts a
``Fraction`` start time and never converts an intermediate time back to float.
``finish_time_s`` is the compatibility API that returns a float for external
output and integration.

Floating-point inputs are interpreted by their shortest decimal representation
(``str(value)``), matching the decimal convention of the S01 fixtures; integer
inputs stay exact integers and never pass through float or string.
"""

from collections.abc import Sequence
from fractions import Fraction
import math

__all__ = ["TraceExhausted", "finish_time_exact_s", "finish_time_s"]

_BYTES_PER_SECOND_PER_MBPS = 125_000


class TraceExhausted(RuntimeError):
    """Raised when the trace ends before the requested size is downloaded."""


def _validate_non_negative_number(value: object, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be an int or float, not bool")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    if value < 0:
        raise ValueError(f"{name} must be non-negative")


def _to_fraction(value: int | float | Fraction) -> Fraction:
    """Convert a validated number using the decimal convention for floats."""
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value)
    return Fraction(str(value))


def _to_float_at_or_below(value: Fraction) -> float:
    """Convert an exact time to float without exceeding it in decimal form.

    The returned float must still read back (through ``str`` and ``Fraction``)
    at or before ``value`` so that chained float calls never start past an
    interval boundary. When rounding to nearest would exceed ``value``, step
    down by the smallest representable amount.
    """
    rounded = float(value)
    while Fraction(str(rounded)) > value:
        rounded = math.nextafter(rounded, -math.inf)
    return rounded


def _validate_inputs(
    rates_mbps: Sequence[float],
    start_s: int | float | Fraction,
    size_bytes: int,
    *,
    allow_fraction_start: bool,
) -> tuple[list[int | float], Fraction]:
    """Validate all S01 arguments and return the raw trace and exact start."""
    if not isinstance(rates_mbps, (list, tuple)) or len(rates_mbps) == 0:
        raise ValueError("rates_mbps must be a non-empty list or tuple")
    raw_rates = list(rates_mbps)
    for index, rate in enumerate(raw_rates):
        _validate_non_negative_number(rate, f"rates_mbps[{index}]")

    allowed_start = (int, float, Fraction) if allow_fraction_start else (int, float)
    if isinstance(start_s, bool) or not isinstance(start_s, allowed_start):
        if allow_fraction_start:
            raise ValueError("start_s must be an int, float, or Fraction, not bool")
        raise ValueError("start_s must be an int or float, not bool")
    if isinstance(start_s, float) and not math.isfinite(start_s):
        raise ValueError("start_s must be finite")
    if not 0 <= start_s <= len(raw_rates):
        raise ValueError("start_s must be within [0, len(rates_mbps)]")

    if isinstance(size_bytes, bool) or not isinstance(size_bytes, int):
        raise ValueError("size_bytes must be an int, not bool")
    if size_bytes < 0:
        raise ValueError("size_bytes must be non-negative")

    return raw_rates, _to_fraction(start_s)


def _compute_finish_time(
    raw_rates: list[int | float], start: Fraction, size_bytes: int
) -> Fraction:
    """Shared exact integration core for both public APIs."""
    if size_bytes == 0:
        return start

    current = start
    remaining = Fraction(size_bytes)
    index = int(current)
    sample_count = len(raw_rates)

    while index < sample_count:
        segment_start = max(current, Fraction(index))
        segment_end = Fraction(index + 1)
        rate_raw = raw_rates[index]
        if rate_raw != 0:
            rate = _to_fraction(rate_raw)
            bytes_per_second = rate * _BYTES_PER_SECOND_PER_MBPS
            capacity = bytes_per_second * (segment_end - segment_start)
            if capacity >= remaining:
                return segment_start + remaining / bytes_per_second
            remaining -= capacity
        index += 1
        current = Fraction(index)

    raise TraceExhausted(
        f"trace ended at {sample_count} s before the requested size completed"
    )


def finish_time_exact_s(
    rates_mbps: Sequence[float],
    start_s: int | float | Fraction,
    size_bytes: int,
) -> Fraction:
    """Return the exact earliest completion time as a ``Fraction``.

    Use this API to chain segment downloads: pass the returned ``Fraction``
    directly as the next ``start_s`` so no intermediate time is rounded to
    float. Use ``finish_time_s`` instead when a float is needed for display or
    external integration.

    Args:
        rates_mbps: Non-empty list or tuple of non-negative finite sample
            rates in Mbps; sample ``i`` applies over ``[i, i + 1)`` seconds.
            Float rates are read by their decimal representation.
        start_s: Absolute time to start downloading, in ``[0, len(rates)]``.
            Accepts ``int``, ``float`` (decimal representation), or
            ``Fraction`` (kept exact).
        size_bytes: Non-negative int number of bytes to download; arbitrary
            precision integers are supported exactly.

    Returns:
        The exact completion time as a ``Fraction``, or the exact ``start_s``
        as a ``Fraction`` when ``size_bytes`` is zero.

    Raises:
        ValueError: If any argument violates the contract, validated for the
            whole trace even when ``size_bytes`` is zero.
        TraceExhausted: If the trace ends before ``size_bytes`` is downloaded.
    """
    raw_rates, start = _validate_inputs(
        rates_mbps, start_s, size_bytes, allow_fraction_start=True
    )
    return _compute_finish_time(raw_rates, start, size_bytes)


def finish_time_s(
    rates_mbps: Sequence[float], start_s: float, size_bytes: int
) -> float:
    """Return the earliest absolute time the download completes as a float.

    This compatibility API is intended for external output and integration.
    For chained segment downloads use ``finish_time_exact_s``, which keeps the
    intermediate times exact as ``Fraction`` values.

    Args:
        rates_mbps: Non-empty list or tuple of non-negative finite sample
            rates in Mbps; sample ``i`` applies over ``[i, i + 1)`` seconds.
            Float rates are read by their decimal representation.
        start_s: Absolute time to start downloading, in ``[0, len(rates)]``.
            Accepts ``int`` or ``float``; a float start is read by its decimal
            representation.
        size_bytes: Non-negative int number of bytes to download; arbitrary
            precision integers are supported exactly.

    Returns:
        The completion time as a float (no fixed rounding), or ``start_s`` as
        a float when ``size_bytes`` is zero.

    Raises:
        ValueError: If any argument violates the contract, validated for the
            whole trace even when ``size_bytes`` is zero.
        TraceExhausted: If the trace ends before ``size_bytes`` is downloaded.
    """
    raw_rates, start = _validate_inputs(
        rates_mbps, start_s, size_bytes, allow_fraction_start=False
    )
    return _to_float_at_or_below(
        _compute_finish_time(raw_rates, start, size_bytes)
    )
