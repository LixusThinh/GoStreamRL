"""Nominal-rate BOLA adaptation for the six-action simulator.

Based on Spiteri, Urgaonkar and Sitaraman, https://arxiv.org/abs/1601.06748
(Figs. 1-2). The simulator handles waiting and hides future segment sizes.
"""

from decimal import Context, Decimal, localcontext
from fractions import Fraction
import math

from ml.environments.abr import BITRATES_KBPS, Observation


def _utilities() -> tuple[Fraction, ...]:
    # Freeze the log approximation once. All later comparisons are rational.
    with localcontext(Context(prec=60)):
        return tuple(Fraction((Decimal(r) / BITRATES_KBPS[0]).ln()) for r in BITRATES_KBPS)


_UTILITY = _utilities()


class NominalBolaPolicy:
    """Choose a nominal rate from pre-wait buffer seconds alone."""

    def __init__(self, *, target_s: int | float | Fraction = 26):
        if isinstance(target_s, float) and math.isfinite(target_s):
            target_s = Fraction(str(target_s))
        if (isinstance(target_s, bool) or not isinstance(target_s, (int, Fraction))
                or target_s <= 0):
            raise ValueError("target_s must be a positive finite duration")
        scale = Fraction(target_s) / (_UTILITY[-1] + 5)
        self._levels = tuple(scale * (u + 5) for u in _UTILITY)

    def reset(self) -> None:
        """No history to clear."""

    def select_action(self, observation: Observation) -> int:
        if not isinstance(observation, Observation):
            raise ValueError("expected a non-terminal Observation")
        buffer = observation.buffer_s
        if not isinstance(buffer, Fraction) or buffer < 0:
            raise ValueError("buffer_s must be a non-negative Fraction")

        # S04 has no idle action. Keep the top rate beyond the target.
        if buffer >= self._levels[-1]:
            return len(BITRATES_KBPS) - 1
        scores = [(level - buffer) / rate
                  for level, rate in zip(self._levels, BITRATES_KBPS, strict=True)]
        return scores.index(max(scores))
