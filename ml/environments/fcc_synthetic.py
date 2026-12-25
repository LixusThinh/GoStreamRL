"""Synthetic 1 s traces whose level follows the FCC MBA per-test distribution in the 0.2-6 Mbps band.

FCC HTTP GET rows carry one mean value per ~10 s test, so they hold no within-test variation. The
level of each trace is sampled from the FCC quantile table (real). The within-trace fluctuation is
an AR(1) process on log-rate whose phi and sigma are assumptions, not FCC measurements.
Output is always labelled ``synthetic``.
"""

import math
import random


def sample_level(u, quantiles, lo=0.2, hi=6.0):
    """Inverse CDF by linear interpolation: points are (0, lo), (1..99 pct, quantiles), (100, hi)."""
    if not 0 <= u <= 1 or len(quantiles) != 99 or list(quantiles) != sorted(quantiles):
        raise ValueError("u must be in [0, 1] and quantiles 99 sorted values")
    xs = [0.0, *range(1, 100), 100.0]
    ys = [lo, *quantiles, hi]
    pos = u * 100
    index = min(int(pos), 99)
    frac = (pos - xs[index]) / (xs[index + 1] - xs[index])
    return ys[index] + frac * (ys[index + 1] - ys[index])


def generate(level, sigma, phi, seconds, seed):
    """Mean-preserving log-AR(1) trace. Returns a tuple of Mbps rounded to 6 decimals."""
    if level <= 0 or sigma < 0 or not 0 <= phi < 1 or seconds < 1:
        raise ValueError("invalid synthetic trace parameters")
    rng = random.Random(seed)
    state = rng.gauss(0, sigma)
    out = []
    for _ in range(seconds):
        out.append(round(level * math.exp(state - sigma * sigma / 2), 6))
        state = phi * state + math.sqrt(1 - phi * phi) * sigma * rng.gauss(0, 1)
    return tuple(out)


def csv_bytes(values):
    return ("second,rate_mbps\n" + "".join(f"{i},{v:.6f}\n" for i, v in enumerate(values))).encode("ascii")
