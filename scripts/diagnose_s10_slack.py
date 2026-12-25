"""Does DDQN finish more windows when the window is longer than 240 s? Validation only.

For each validation window it re-runs the greedy final model and the Fixed(300 kbps) policy on the same
start point with a longer slice (240, 360, 480 s, only where the file is long enough) and prints completion rates."""

import argparse
import json
from pathlib import Path
import sys

import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.agents.ddqn import DoubleDQN
from ml.environments.episodes import Window
from ml.evaluation.benchmark import SEGMENT_COUNT, SEGMENT_DURATION_S, cbr_video_segments
from ml.training.pilot import _configure_single_thread
from ml.training import s10


class FixedAgent:
    def select_action(self, state, epsilon=0.0):
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--durations", type=int, nargs="+", default=[240, 360, 480])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    _configure_single_thread()
    segments = cbr_video_segments(SEGMENT_COUNT, SEGMENT_DURATION_S)
    windows, _ = s10.split_windows("validation", 240)
    lengths = {w.file: (s10.NETWORK / w.file).read_bytes().count(b"\n") - 1 for w in windows}
    agents = []
    for model in sorted(args.runs.glob("*/online.pt")):
        agent = DoubleDQN(seed=0)
        agent.online.load_state_dict(torch.load(model))
        agents.append((model.parent.name, agent))
    result = {}
    for duration in args.durations:
        usable = [w for w in windows if w.start_s + duration <= lengths[w.file]]
        done = {"fixed": 0}
        for name, _ in agents:
            done[name] = 0
        for window in usable:
            longer = Window(window.source, window.group, window.split, window.file, window.sha256, window.start_s, duration)
            row = s10._run_episode(FixedAgent(), longer, s10.NETWORK, segments, epsilon=0.0, train=False)
            done["fixed"] += row["exhausted_at"] is None
            for name, agent in agents:
                row = s10._run_episode(agent, longer, s10.NETWORK, segments, epsilon=0.0, train=False)
                done[name] += row["exhausted_at"] is None
        seeds = [done[n] for n, _ in agents]
        result[str(duration)] = {"windows": len(usable), "fixed_completed": done["fixed"],
                                 "ddqn_completed_per_seed": seeds,
                                 "ddqn_completed_mean": sum(seeds) / len(seeds) if seeds else None}
        print(duration, result[str(duration)], flush=True)
    args.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
