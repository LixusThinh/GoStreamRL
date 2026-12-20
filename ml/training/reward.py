"""Training-time reward transformation for GoStreamRL.

Raw QoE remains the evaluation output.  This module only optionally clips an
already computed per-step reward for training; it never imports or modifies the
evaluation code and never clips implicitly.
"""

import math

__all__ = ["training_reward"]


def _to_finite_float(value: object, name: str) -> float:
    """Validate an int or float and return it as a finite float."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be an int or float, not bool")
    try:
        result = float(value)
    except (OverflowError, ValueError) as exc:
        raise ValueError(f"{name} must be representable as a finite float") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


def training_reward(
    raw_reward: int | float,
    *,
    clip_abs: int | float | None = None,
) -> float:
    """Return a raw reward unchanged, or clip it symmetrically per step.

    Args:
        raw_reward: Raw per-segment QoE reward as an int or float that fits in
            a finite float.
        clip_abs: Optional positive symmetric bound ``c``; the result is kept
            in ``[-c, c]``.  ``None`` means no clipping.

    Returns:
        The raw reward as a float, or its clipped value when ``clip_abs`` is
        given.

    Raises:
        ValueError: If either argument is invalid, a bound is not strictly
            positive, or a value cannot be represented as a finite float.
    """
    value = _to_finite_float(raw_reward, "raw_reward")
    if clip_abs is None:
        return value

    bound = _to_finite_float(clip_abs, "clip_abs")
    if bound <= 0:
        raise ValueError("clip_abs must be positive")
    return max(-bound, min(value, bound))
