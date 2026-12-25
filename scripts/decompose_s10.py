"""Mean bitrate, switches, rebuffer of final S10 models vs baselines on the 360 s validation windows."""

import json
from pathlib import Path
import statistics as st
import sys

import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.agents.ddqn import DoubleDQN
from ml.evaluation.benchmark import SEGMENT_COUNT, SEGMENT_DURATION_S, cbr_video_segments
from ml.training import s10
from ml.training.pilot import _configure_single_thread

POLICIES = ("FixedPolicy", "ThroughputPolicy", "LinearBufferPolicy", "NominalBolaPolicy")
_configure_single_thread()
bench = json.loads((ROOT / "experiments/runs/s09-w360/benchmark.json").read_text())["sets"]["validation/zero"]
base = {}
for row in bench["rows"]:
    base.setdefault(row["scenario"], {})[row["policy"]] = row
windows, _ = s10.split_windows("validation", 360)
by_name = {f"{w.file}@{w.start_s}": w for w in windows}
usable = [n for n in by_name if n in base and all(base[n][p]["exhausted_at"] is None for p in POLICIES)]
segments = cbr_video_segments(SEGMENT_COUNT, SEGMENT_DURATION_S)
for p in POLICIES:
    r = [base[n][p] for n in usable]
    print(f"{p:20s} bitrate={st.fmean(x['bitrate_kbps'] for x in r):7.1f} switches={st.fmean(x['switch_count'] for x in r):5.1f} "
          f"rebuf={st.fmean(x['rebuffer_ratio'] for x in r):.4f} startup={st.fmean(x['startup_s'] for x in r):.2f}")
agg = []
for model in sorted(Path(sys.argv[1]).glob("*/online.pt")):
    agent = DoubleDQN(seed=0)
    agent.online.load_state_dict(torch.load(model))
    rows = [s10._run_episode(agent, by_name[n], s10.NETWORK, segments, epsilon=0.0, train=False) for n in usable]
    rows = [r for r in rows if r["exhausted_at"] is None]
    agg.append((st.fmean(r["bitrate_kbps"] for r in rows), st.fmean(r["switch_count"] for r in rows),
                st.fmean(r["rebuffer_ratio"] for r in rows), st.fmean(r["startup_s"] for r in rows)))
print(f"{'DDQN (mean of seeds)':20s} bitrate={st.fmean(a[0] for a in agg):7.1f} switches={st.fmean(a[1] for a in agg):5.1f} "
      f"rebuf={st.fmean(a[2] for a in agg):.4f} startup={st.fmean(a[3] for a in agg):.2f}")


class ForcedFirst:
    """Same model, but the first segment is always the lowest bitrate (as the baselines do)."""

    def __init__(self, agent):
        self.agent, self.first = agent, True

    def select_action(self, state, epsilon=0.0):
        if self.first:
            self.first = False
            return 0
        return self.agent.select_action(state, epsilon)


agg = []
for model in sorted(Path(sys.argv[1]).glob("*/online.pt")):
    base_agent = DoubleDQN(seed=0)
    base_agent.online.load_state_dict(torch.load(model))
    rows = [s10._run_episode(ForcedFirst(base_agent), by_name[n], s10.NETWORK, segments, epsilon=0.0, train=False) for n in usable]
    done = [r for r in rows if r["exhausted_at"] is None]
    agg.append((st.fmean(r["qoe_per_segment"] for r in done), st.fmean(r["bitrate_kbps"] for r in done),
                st.fmean(r["rebuffer_ratio"] for r in done), st.fmean(r["startup_s"] for r in done), len(done)))
print(f"DDQN first segment forced to 300 kbps: qoe={st.fmean(a[0] for a in agg):.3f}±{st.pstdev(a[0] for a in agg):.3f} "
      f"bitrate={st.fmean(a[1] for a in agg):.1f} rebuf={st.fmean(a[2] for a in agg):.4f} startup={st.fmean(a[3] for a in agg):.2f} finished={st.fmean(a[4] for a in agg):.1f}/{len(usable)}")
