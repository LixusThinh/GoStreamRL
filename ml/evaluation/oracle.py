"""Offline oracle: best achievable action sequence when the whole trace is known in advance.

Approximate dynamic programming over (segment, previous bitrate, buffer bin) with the same
transition rules as ``ABREnvironment`` (float arithmetic). The returned actions are a real,
feasible sequence, so replaying them in the exact simulator gives a QoE that no online policy
using the same information-free rules is guaranteed to reach: it is a practical upper reference,
not a proof of optimality. Buffer bins keep, per (previous action, bin), the best-total state and the earliest-finishing state.
"""

from bisect import bisect_left
from math import log

BITRATES_KBPS = (300, 750, 1200, 1850, 2850, 4300)
STALL_PENALTY_PER_S = 2.66
BUFFER_BIN_S = 0.25


def _prefix_bytes(rates_mbps):
    cum = [0.0]
    for rate in rates_mbps:
        cum.append(cum[-1] + rate * 125_000)
    return cum


def _finish(cum, rates, start, size):
    """Earliest completion time, or None if the trace ends first."""
    if size == 0:
        return start
    k = int(start)
    if k >= len(rates):
        return None
    base = cum[k] + rates[k] * 125_000 * (start - k)
    target = base + size
    if target > cum[-1] + 1e-9:
        return None
    j = bisect_left(cum, target) - 1
    j = max(j, k)
    return j + (target - cum[j]) / (rates[j] * 125_000)


def oracle_actions(rates_mbps, segments, capacity_s=30, start_s=0, bin_s=BUFFER_BIN_S):
    """Return (actions, mean_qoe) maximising mean QoE, or None when no sequence completes the video."""
    rates = tuple(float(r) for r in rates_mbps)
    cum = _prefix_bytes(rates)
    quality = [log(b / 300) for b in BITRATES_KBPS]
    level = {(None, 0, 0): (0.0, float(start_s), 0.0, None)}
    history = []
    for index, (sizes, duration) in enumerate(segments):
        duration = float(duration)
        nxt = {}
        for pkey, (total, now, buf, _) in level.items():
            prev = pkey[0]
            wait = max(0.0, buf + duration - capacity_s)
            request = now + wait
            if request > len(rates):
                continue
            for action, size in enumerate(sizes):
                finish = _finish(cum, rates, request, size)
                if finish is None:
                    continue
                balance = buf - wait - (finish - request)
                stall = max(0.0, -balance) if index else 0.0
                score = quality[action] - STALL_PENALTY_PER_S * stall
                if prev is not None:
                    score -= abs(quality[action] - quality[prev])
                new_buf = max(0.0, balance) + duration
                new_total = total + score
                node = (new_total, finish, new_buf, pkey)
                best_key = (action, int(new_buf / bin_s), 0)
                safe_key = (action, int(new_buf / bin_s), 1)
                if best_key not in nxt or new_total > nxt[best_key][0]:
                    nxt[best_key] = node
                # Also keep the earliest-finishing state, so greedy QoE pruning cannot discard the only
                # path that still completes before the trace ends.
                held = nxt.get(safe_key)
                if held is None or (finish, -new_total) < (held[1], -held[0]):
                    nxt[safe_key] = node
        if not nxt:
            return None
        history.append(level)
        level = nxt
    levels = history + [level]
    key = max(level, key=lambda k: level[k][0])
    total = level[key][0]
    actions = []
    for depth in range(len(levels) - 1, 0, -1):
        actions.append(key[0])
        key = levels[depth][key][3]
    actions.reverse()
    return tuple(actions), total / len(segments)
