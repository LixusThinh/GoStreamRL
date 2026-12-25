"""S10 CLI: python -B scripts/train_s10.py --seed 17 --epochs 15 --output experiments/runs/s10/17"""

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--epochs", type=int, default=15)
    parser.add_argument("--window-s", type=int, default=240)
    parser.add_argument("--eval-every", type=int, default=3)
    parser.add_argument("--stall-extra", type=float, default=0.0)
    parser.add_argument("--trunc-penalty", type=float, default=0.0)
    parser.add_argument("--hard-sampling", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    from ml.training.s10 import train
    train(args.seed, args.epochs, args.output, args.window_s, args.eval_every, args.stall_extra, args.hard_sampling, args.trunc_penalty)
