"""Matched replay of the four deterministic baseline configurations."""

from dataclasses import dataclass
from fractions import Fraction
from math import fsum

from ml.agents.baselines import FixedPolicy, LinearBufferPolicy, ThroughputPolicy
from ml.agents.bola import NominalBolaPolicy
from ml.environments.abr import ABREnvironment, EpisodeResult
from ml.environments.trace_clock import TraceExhausted
from ml.evaluation.rollout import run_policy


@dataclass(frozen=True)
class Scenario:
    name: str
    rates_mbps: list | tuple
    segments: list | tuple
    start_s: int | float | Fraction = 0
    capacity_s: int | float | Fraction = 30


@dataclass(frozen=True)
class Replay:
    scenario: str
    policy: str
    episode: EpisodeResult | None
    exhausted_at: int | None


@dataclass(frozen=True)
class Summary:
    policy: str
    completed: int
    exhausted: int
    matched: int
    mean_qoe_per_segment: float | None
    mean_bitrate_kbps: Fraction | None
    mean_rebuffer_ratio: Fraction | None
    mean_startup_s: Fraction | None
    mean_switch_count: Fraction | None


@dataclass(frozen=True)
class Comparison:
    rows: tuple[Replay, ...]
    matched_names: tuple[str, ...]
    summaries: tuple[Summary, ...]


_POLICIES = (FixedPolicy, ThroughputPolicy, LinearBufferPolicy, NominalBolaPolicy)


def _summarize(name: str, rows: list[Replay], matched: set[str]) -> Summary:
    complete = [r for r in rows if r.policy == name and r.episode is not None]
    episodes = [r.episode for r in complete if r.scenario in matched]
    n = len(episodes)
    counts = (name, len(complete), len(rows) // len(_POLICIES) - len(complete), n)
    if not n:
        return Summary(*counts, None, None, None, None, None)

    # Each matched scenario has equal weight, even with different segment counts.
    return Summary(
        *counts,
        fsum(e.qoe.mean_qoe for e in episodes) / n,
        sum(Fraction(sum(e.bitrates_kbps), len(e.bitrates_kbps)) for e in episodes) / n,
        sum(e.qoe.rebuffer_ratio for e in episodes) / n,
        sum(e.playback.startup_s for e in episodes) / n,
        Fraction(sum(e.qoe.switch_count for e in episodes), n),
    )


def compare_baselines(scenarios: list[Scenario] | tuple[Scenario, ...]) -> Comparison:
    """Replay default policies, recording every failure and matching by scenario."""
    if not isinstance(scenarios, (list, tuple)) or not scenarios:
        raise ValueError("expected a non-empty list or tuple of scenarios")
    seen = set()
    for case in scenarios:
        if not isinstance(case, Scenario) or not isinstance(case.name, str):
            raise ValueError("expected a named Scenario")
        if not case.name.strip() or case.name in seen:
            raise ValueError("scenario names must be nonblank and unique")
        seen.add(case.name)

    rows = []
    matched = []
    for case in scenarios:
        # S04 snapshots inputs and run_policy resets to the original offset.
        env = ABREnvironment(case.rates_mbps, case.segments,
                             start_s=case.start_s, capacity_s=case.capacity_s)
        all_complete = True
        for factory in _POLICIES:
            try:
                episode = run_policy(env, factory())
            except TraceExhausted:
                all_complete = False
                rows.append(Replay(case.name, factory.__name__, None,
                                   env.observation.segment_index))
            else:
                rows.append(Replay(case.name, factory.__name__, episode, None))
        if all_complete:
            matched.append(case.name)

    common = set(matched)
    summaries = tuple(_summarize(p.__name__, rows, common) for p in _POLICIES)
    return Comparison(tuple(rows), tuple(matched), summaries)
