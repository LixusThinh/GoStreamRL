"""S10: multi-epoch, multi-seed CPU Double DQN on the locked network-v2 split (train/validation only)."""

import csv
import math
from hashlib import sha256
import json
from pathlib import Path
import platform
import random

import torch

from ml.agents.ddqn import DoubleDQN
from ml.environments.abr import BITRATES_KBPS
from ml.environments.episodes import Window
from ml.training.pilot import _configure_single_thread, epsilon_for_episode, serialize_report, _format_row
from ml.environments.rl import RLABREnvironment, RLStep
from ml.environments.episodes import load_window
from ml.evaluation.benchmark import BUFFER_CAPACITY_S, SLICE_START_S
from dataclasses import replace
from ml.evaluation.benchmark import SEGMENT_COUNT, SEGMENT_DURATION_S, cbr_video_segments

ROOT = Path(__file__).resolve().parents[2]
NETWORK = ROOT / "datasets" / "processed" / "network-v2"
MANIFESTS = ROOT / "datasets" / "manifests"
ALLOWED = ("train", "validation")
HARD_WEIGHT = 4.0
STALL_PENALTY_PER_S = 2.66


def _run_episode(agent, window, traces_dir, segments, *, epsilon, train, stall_extra=0.0, trunc_penalty=0.0):
    """Same loop as the S17 pilot. With stall_extra > 0 the training reward is lowered by
    stall_extra * 2.66 * stall_s, where stall_s is recovered exactly from raw_qoe; evaluation is unshaped."""
    env = RLABREnvironment(load_window(traces_dir, window), segments, start_s=SLICE_START_S,
                           capacity_s=BUFFER_CAPACITY_S, clip_abs=None)
    actions, exhausted_at, previous = [], None, None
    while env.state is not None:
        state = env.state
        action = agent.select_action(state, epsilon=epsilon)
        actions.append(action)
        step = env.step(action)
        if train and not step.truncated:
            if stall_extra:
                quality = math.log(BITRATES_KBPS[action] / 300)
                switch = 0.0 if previous is None else abs(quality - math.log(BITRATES_KBPS[previous] / 300))
                stall = max(0.0, (quality - switch - step.raw_qoe) / STALL_PENALTY_PER_S)
                step = replace(step, reward=step.reward - stall_extra * STALL_PENALTY_PER_S * stall)
            previous = action
        if train and step.truncated and trunc_penalty:
            # Assumption, not measured: an unfinished video costs trunc_penalty per segment not played.
            penalty = trunc_penalty * (len(segments) - step.segment_index)
            step = RLStep(state=None, reward=-penalty, raw_qoe=-penalty, terminated=True, truncated=False,
                          segment_index=step.segment_index)
            agent.observe(state, action, step)
            agent.learn()
            exhausted_at = step.segment_index
            break
        if train and agent.observe(state, action, step):
            agent.learn()
        if step.truncated:
            exhausted_at = step.segment_index
            break
    return _format_row(window, actions, exhausted_at, env)


def split_windows(split, window_s=240, mode="zero"):
    if split not in ALLOWED:
        raise ValueError(f"S10 may only use {ALLOWED}, got {split!r}")
    lock = json.loads((MANIFESTS / "SPLIT_LOCK.json").read_text())
    out = []
    with (MANIFESTS / "network_traces.csv").open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            if row["status"] != "converted" or row["split"] != split:
                continue
            file = f"{mode}/{row['trace_id']}.csv"
            digest = row[f"csv_sha256_{mode}"]
            data = (NETWORK / file).read_bytes()
            if sha256(data).hexdigest() != digest:
                raise ValueError(f"sha256 mismatch: {file}")
            seconds = data.count(b"\n") - 1
            for start in range(0, seconds - window_s + 1, window_s):
                out.append(Window(row["dataset_id"], row["split_group"], split, file, digest, start, window_s))
    return out, lock


def train(seed, epochs, output, window_s=240, eval_every=3, stall_extra=0.0, hard_sampling=False, trunc_penalty=0.0):
    _configure_single_thread()
    out = Path(output)
    if out.exists():
        raise FileExistsError(out)
    train_windows, lock = split_windows("train", window_s)
    val_windows, _ = split_windows("validation", window_s)
    segments = cbr_video_segments(SEGMENT_COUNT, SEGMENT_DURATION_S)
    agent = DoubleDQN(seed=seed)
    rng = random.Random(seed)
    total = epochs * len(train_windows)
    episode, curve, train_rows = 0, [], []
    hardness = {}
    for epoch in range(1, epochs + 1):
        if hard_sampling and hardness:
            weights = [1.0 + HARD_WEIGHT * hardness.get(f"{w.file}@{w.start_s}", 0.0) for w in train_windows]
            order = rng.choices(list(train_windows), weights=weights, k=len(train_windows))
        else:
            order = list(train_windows)
            rng.shuffle(order)
        rows = []
        for window in order:
            row = _run_episode(agent, window, NETWORK, segments,
                               epsilon=epsilon_for_episode(episode, total), train=True,
                               stall_extra=stall_extra, trunc_penalty=trunc_penalty)
            rows.append(row)
            hardness[row["scenario"]] = float(row["rebuffer_ratio"] or 0.0) + (1.0 if row["exhausted_at"] is not None else 0.0)
            episode += 1
        train_rows = rows
        if epoch % eval_every == 0 or epoch == epochs:
            val = [_run_episode(agent, w, NETWORK, segments, epsilon=0.0, train=False) for w in val_windows]
            done = [r for r in val if r["qoe_per_segment"] is not None]
            curve.append({"epoch": epoch, "updates": agent.updates, "validation_completed": len(done),
                          "validation_windows": len(val),
                          "validation_mean_qoe_completed": sum(r["qoe_per_segment"] for r in done) / len(done) if done else None})
            print(f"seed {seed} epoch {epoch} {curve[-1]}", flush=True)
    report = {"config": {"seed": seed, "epochs": epochs, "window_s": window_s, "episodes": total,
                         "python": platform.python_version(), "torch": torch.__version__,
                         "split_lock_sha256": sha256((MANIFESTS / "SPLIT_LOCK.json").read_bytes()).hexdigest(),
                         "ladder_kbps": list(BITRATES_KBPS), "epsilon": "linear 1.0 -> 0.05 over all episodes",
                         "model_selection": "none; final epoch reported, curve is diagnostic only",
                         "stall_extra": stall_extra, "hard_sampling": hard_sampling,
                         "trunc_penalty_per_segment": trunc_penalty},
              "updates": agent.updates, "curve": curve, "last_train_epoch": train_rows, "validation": val}
    out.mkdir(parents=True)
    with (out / "report.json").open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(serialize_report(report))
    with (out / "online.pt").open("xb") as stream:
        torch.save({k: v.detach().cpu().clone() for k, v in agent.online.state_dict().items()}, stream)
    return report
