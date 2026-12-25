"""Synthetic two-state Markov outage injection for stress copies of measured traces."""

from hashlib import sha256
import random


def estimate_markov(series_list):
    """Fit (p_start, p_end) from observed zero-second runs. Raises if no outage was observed."""
    runs = outage_s = up_s = 0
    for series in series_list:
        previous = False
        for value in series:
            down = value == 0
            runs += down and not previous
            outage_s += down
            up_s += not down
            previous = down
    if runs == 0 or up_s == 0:
        raise ValueError("no observed outage to fit")
    return dict(p_start=runs / up_s, p_end=runs / outage_s, runs=runs, outage_s=outage_s, up_s=up_s)


def inject(series, p_start, p_end, seed):
    """Return (stressed copy, outage_seconds, outage_runs). Input is never modified.

    Starts up. An up second begins an outage with p_start; an outage second continues with
    probability 1 - p_end. Outage seconds are 0 bytes. outage_seconds counts all outage seconds,
    including those that were already zero.
    """
    if not (0 < p_start < 1 and 0 < p_end <= 1):
        raise ValueError("probabilities out of range")
    rng = random.Random(seed)
    out, down, seconds, runs = [], False, 0, 0
    for value in series:
        was_down = down
        down = rng.random() >= p_end if was_down else rng.random() < p_start
        runs += down and not was_down
        seconds += down
        out.append(0 if down else value)
    return tuple(out), seconds, runs


def derive_seed(base_seed, trace_id):
    return int(sha256(f"{base_seed}:{trace_id}".encode()).hexdigest()[:16], 16)
