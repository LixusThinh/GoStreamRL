# Reproducing this checkout

This note describes public `main` at `2c1d953ca5212805fe1bc514e6caffd8a8231271` (`2c1d953`). In this clone that commit is also `portfolio/GoStreamRL`. It uses the committed synthetic fixtures and the Python standard library. It does not use the `develop` branch, fetch network traces, or train a policy.

Run every command below from the repository root. The reference interpreter for this run was Python 3.11.9. The simulator imports only the standard library, so no package install is required.

## Historical counts are not this tree

[README.md](../../README.md) records an earlier reference run, also on Python 3.11.9, in which 116 unit tests and 40 fixture cases passed. Its table covers only the S01–S04 fixtures: 6 + 12 + 14 + 8 = 40. That paragraph is a historical reference. It is not a recount of this checkout.

This tree, measured below, has 187 unit tests and 46 named JSON fixture cases, plus two inline synthetic checks (S06 and S07) that have no JSON file. The extra tests and the S05–S07 checkers were already on this commit. This note does not reconstruct which 116 methods the older reference included.

## What each checker verifies

These scripts check software invariants on synthetic inputs. A pass is not an estimate of policy quality. Risk-aware Double DQN is not implemented here; see the last section.

| Command | Source under test | Inventory | Invariants |
| --- | --- | --- | --- |
| `python -B scripts/check_s01.py` | [ml/environments/trace_clock.py](../../ml/environments/trace_clock.py) | [tests/fixtures/s01_clock.json](../../tests/fixtures/s01_clock.json), 6 cases | Sample `i` covers `[i, i+1)` seconds. One Mbps is 125,000 bytes/s. Partial intervals, outages, and a zero-byte download that stays at the start time match hand arithmetic. A positive download does not finish inside a non-positive sample. `TraceExhausted` is a `RuntimeError` raised when the trace cannot supply the requested bytes. A negative rate is a `ValueError` even for an empty download. |
| `python -B scripts/check_s02.py` | [ml/environments/playback.py](../../ml/environments/playback.py) | [tests/fixtures/s02_playback.json](../../tests/fixtures/s02_playback.json), 12 cases | Startup delay is the first download and is not a stall. Later stall time is download time beyond the buffer available at the request. The player waits only enough to keep the incoming segment inside the buffer, and that wait advances the network clock. Buffer occupancy after each arrival, stall totals, and the session end time satisfy the fixture conservation identity. An unfinished last request raises `TraceExhausted` and yields no summary. Inputs are not mutated. |
| `python -B scripts/check_s03.py` | [ml/evaluation/qoe.py](../../ml/evaluation/qoe.py), [ml/training/reward.py](../../ml/training/reward.py) | [tests/fixtures/s03_qoe.json](../../tests/fixtures/s03_qoe.json), 14 cases | Per-segment score is `ln(R/300) - (133/50)·stall - |Δln|`, with no switch penalty on the first segment. The session total is the sum of those raw scores. The rebuffering ratio is exact stall time over playback time after startup. `training_reward` leaves a score unchanged unless `clip_abs` is set, and clipping does not change the reported QoE. |
| `python -B scripts/check_s04.py --sweep` | [ml/environments/abr.py](../../ml/environments/abr.py) | [tests/fixtures/s04_abr.json](../../tests/fixtures/s04_abr.json), 8 cases, plus an inline sweep | An action is an index into the ladder 300, 750, 1200, 1850, 2850, 4300 kbps. The observation exposes duration, remaining segments, buffer occupancy, and the previous download only. Unchosen sizes and future rates do not change the current observation. A failed transfer rolls back. `result()` is available only after every segment completes. The sweep compares every three-action prefix on six synthetic networks with batch playback: 835 complete episodes, 461 exhausted prefixes, and 2797 successful steps. Those three counts sum as `835 + 461 = 1296 = 6 × 6³`. |
| `python -B scripts/check_s05.py --sweep` | [ml/agents/baselines.py](../../ml/agents/baselines.py), [ml/evaluation/rollout.py](../../ml/evaluation/rollout.py) | [tests/fixtures/s05_baselines.json](../../tests/fixtures/s05_baselines.json), 6 cases, plus an inline sweep | The fixed rule repeats one index, defaulting to the lowest rate. The throughput rule starts at that rate, then keeps the highest ladder rate that fits under 80 percent of the harmonic mean of the last five positive measurements. The linear buffer rule maps buffer occupancy from 5 seconds to 20 seconds onto the same ladder. `run_policy` resets the environment and the policy, and it propagates `TraceExhausted` and `ValueError` without retrying. The sweep checks 30 threshold boundaries and 4374 throughput histories. |
| `python -B scripts/check_s06.py` | [ml/agents/bola.py](../../ml/agents/bola.py) | No JSON fixture. Inline synthetic inputs. | Nominal BOLA uses buffer occupancy and nominal bitrate, not future byte sizes. Adjacent-rate crossovers are checked at high precision: 30 probes and 3603 buffer levels across three targets. A constant 1 Mbps replay checks the default 26-second target, reset, clipping independence, waiting, and exhaustion. |
| `python -B scripts/check_s07.py` | [ml/evaluation/paired.py](../../ml/evaluation/paired.py) | No JSON fixture. Four synthetic scenarios, 16 replays. | Means use only scenarios completed by all four policies. Completion and exhaustion are counted separately. An empty intersection leaves the means undefined. Order and repeatability are checked. Details are in the comparison section. |

S01–S05 together are 6 + 12 + 14 + 8 + 6 = 46 named fixture cases. S06 and S07 add no JSON cases.

The same tree also contains [scripts/check_s08.py](../../scripts/check_s08.py), [scripts/check_s09.py](../../scripts/check_s09.py), and [scripts/check_s10.py](../../scripts/check_s10.py). They were not part of this run. Do not treat them as passed here. `check_s09.py` exercises the download workflow with stand-ins; actually fetching the public traces is a separate, networked step and was not done.

Unit tests live under [tests/](../../tests/). The method count in this checkout is 187, matching the discover run below:

| File | `test_*` methods |
| --- | ---: |
| [tests/test_abr.py](../../tests/test_abr.py) | 11 |
| [tests/test_baselines.py](../../tests/test_baselines.py) | 17 |
| [tests/test_bola.py](../../tests/test_bola.py) | 13 |
| [tests/test_network_data.py](../../tests/test_network_data.py) | 8 |
| [tests/test_paired.py](../../tests/test_paired.py) | 8 |
| [tests/test_playback.py](../../tests/test_playback.py) | 22 |
| [tests/test_qoe.py](../../tests/test_qoe.py) | 15 |
| [tests/test_reward.py](../../tests/test_reward.py) | 7 |
| [tests/test_rollout.py](../../tests/test_rollout.py) | 8 |
| [tests/test_trace_clock.py](../../tests/test_trace_clock.py) | 61 |
| [tests/test_trace_csv.py](../../tests/test_trace_csv.py) | 8 |
| [tests/test_trace_preprocess.py](../../tests/test_trace_preprocess.py) | 9 |

`test_network_data.py` mocks the downloader. A passing unit test does not mean an external trace was fetched.

## Commands verified on this commit

```text
python -B scripts/check_s01.py
python -B scripts/check_s02.py
python -B scripts/check_s03.py
python -B scripts/check_s04.py --sweep
python -B scripts/check_s05.py --sweep
python -B scripts/check_s06.py
python -B scripts/check_s07.py
python -B -m unittest discover -s tests
```

On Python 3.11.9, each command exited 0. The checker summaries were:

```text
Fixture arithmetic verified: 6 cases
Verified 12 S02 fixture timelines
Verified 14 S03 references
Verified 8 S04 references against S02 and S03
PASS sweep: 835 complete, 461 exhausted, 2797 successful steps
Verified 6 S05 references
PASS 30 threshold checks and 4374 throughput histories
PASS 30 crossover probes and 3603 buffer levels
PASS 16 replays, matched means, order, repeatability and empty intersection
Ran 187 tests in 0.671s
OK
```

Each fixture case also printed `PASS` with its name. The README command list stops before `check_s05.py --sweep`, `check_s06.py`, and `check_s07.py`. Those three are part of this tree and were included above.

## One offline example

The trace is four one-second samples: 1 Mbps, an outage, another outage, then 1 Mbps. Each segment is 125,000 bytes and 1 second of media. Both nominal labels are the ladder floor, 300 kbps. The default buffer capacity is 30 seconds. From the repository root, pass the block to `python -B -`:

```python
from ml.environments.playback import simulate_playback
from ml.evaluation.qoe import evaluate_qoe

# Sample i covers [i, i+1) seconds. 1 Mbps delivers 125_000 bytes per second.
trace_mbps = [1, 0, 0, 1]
segments = [(125_000, 1), (125_000, 1)]  # (bytes, seconds of media)

playback = simulate_playback(trace_mbps, segments)
score = evaluate_qoe(playback, [300, 300])  # nominal kbps, both at the ladder floor

print("startup_delay_s", playback.startup_s)
print("rebuffer_s", playback.rebuffer_s)
print("buffer_after_s", playback.steps[0].buffer_s, playback.steps[1].buffer_s)
print("stall_s", playback.steps[0].stall_s, playback.steps[1].stall_s)
print("end_s", playback.end_s)
print("rebuffer_ratio", score.rebuffer_ratio)
print("total_qoe", score.total_qoe)
```

Observed output:

```text
startup_delay_s 1
rebuffer_s 2
buffer_after_s 1 1
stall_s 0 2
end_s 5
rebuffer_ratio 1/2
total_qoe -5.32
```

Times and buffer levels are seconds. The ratio is dimensionless. `total_qoe` is the sum of two log scores, not a time.

Hand check, using [ml/environments/trace_clock.py](../../ml/environments/trace_clock.py) and [ml/environments/playback.py](../../ml/environments/playback.py):

1. One Mbps delivers 125,000 bytes in one second, so the first segment requested at 0 seconds finishes at 1 second. Startup delay is that first transfer, 1 second. It is not a stall. The buffer then holds 1 second of media.
2. The next segment also lasts 1 second, and the default capacity is 30 seconds, so the player does not wait. The request starts at 1 second with 1 second of media buffered.
3. The samples covering `[1, 2)` and `[2, 3)` deliver nothing. The sample covering `[3, 4)` delivers the remaining 125,000 bytes, so the download finishes at 4 seconds. Download duration is 3 seconds. The buffered second covers the first of those three, and the other two are a stall. Rebuffering is 2 seconds.
4. The buffer is empty when the second segment arrives, then holds that segment: 1 second. Playback ends at 4 + 1 = 5 seconds.

The ratio in [ml/evaluation/qoe.py](../../ml/evaluation/qoe.py) is stall time divided by playback time after startup:

```text
end_s - first_request_s - startup_s = 5 - 0 - 1 = 4 seconds
rebuffer_s / 4 seconds = 2/4 = 1/2
```

The same value is stall time over media plus stall, `2 / (1 + 1 + 2)`. Startup is in neither part. Intentional waiting is 0 seconds here. When it is positive, it overlaps playback and is not added to the denominator.

Both labels are 300 kbps, so each quality term is `ln(1) = 0` and there is no switch. The stall weight is `133/50` per second. The exact penalty is `(133/50) × 2 = 133/25 = 5.32` before the single conversion to float. The printed total is `-5.32`. That is a scoring identity for this input, not a policy result.

## Matched scenarios and incomplete traces

[ml/evaluation/paired.py](../../ml/evaluation/paired.py) replays four policies on each named scenario: `FixedPolicy`, `ThroughputPolicy`, `LinearBufferPolicy`, and `NominalBolaPolicy`. A name enters `matched_names` only when every policy finishes that scenario. `Summary.matched` is the size of that intersection. It is the denominator of all five conditional means.

Each matched scenario has equal weight, even when the videos have different numbers of segments. `mean_qoe_per_segment` averages each scenario's own per-segment mean, then divides by the number of matched scenarios. It does not pool segments across scenarios, and it does not divide by the number of scenarios a single policy finished.

`completed` and `exhausted` are per-policy counts over every scenario supplied. Their sum is the number of scenarios. A policy can complete a scenario that another policy exhausts. That scenario is then absent from every mean, including the means of the policies that finished it. Report `completed`, `exhausted`, and `matched` beside any mean. Dropping a difficult trace changes the comparison, and the conditional mean can look better than a comparison that kept the trace.

If the intersection is empty, `matched` is 0 and every mean is `None`. That is not a score of zero.

[scripts/check_s07.py](../../scripts/check_s07.py) pins this accounting on four synthetic scenarios and 16 replays. It is a software check. The numbers below are the identities that script asserts; they are not a ranking and not an estimate of streaming quality.

The matched set is `single` and `outage`, so the denominator is 2, not 4.

| Policy | Completed | Exhausted | Matched | Mean rebuffering ratio | Mean startup |
| --- | ---: | ---: | ---: | --- | --- |
| FixedPolicy | 3 | 1 | 2 | 5/16 | 3/4 second |
| ThroughputPolicy | 2 | 2 | 2 | 5/16 | 3/4 second |
| LinearBufferPolicy | 3 | 1 | 2 | 5/16 | 3/4 second |
| NominalBolaPolicy | 3 | 1 | 2 | 5/16 | 3/4 second |

Why the shared ratio is 5/16, not a segment-weighted ratio:

- `single` starts at 1/2 second on a 2 Mbps sample and downloads 125,000 bytes. That transfer takes 1/2 second, so startup is 1/2 second and the stall is 0. The ratio is 0. The media lasts 4 seconds, but that duration does not add a second term to the cross-scenario denominator.
- `outage` is the longer outage already worked in the README: 5 seconds of stall and 3 seconds of media, so its ratio is 5/8 and its startup is 1 second.
- The mean of those two scenario ratios is `(0 + 5/8) / 2 = 5/16`. The mean startup is `(1/2 + 1) / 2 = 3/4` second.

On both of those scenarios every representation has the same byte size, so the four policies share the stall timing. Nominal bitrate can still differ inside the matched set. The checker records that difference. It does not turn it into a quality claim.

The other two scenarios show how an incomplete trace leaves the comparison:

- `offline` is a zero-rate trace. All four policies exhaust at segment index 0. It increments every `exhausted` count and adds nothing to `matched`.
- `partial` fits the lowest representation and exhausts a larger second-segment size. `ThroughputPolicy` exhausts at segment index 1. The other three finish. Because one policy failed, `partial` is not in `matched_names`. The three finished episodes are omitted from every mean. Comparing `ThroughputPolicy` on its two completions with another policy on its three completions would mix different scenario sets. The matched denominator refuses that mix.
- Passing only `partial` and `offline` makes the intersection empty. Every mean is `None`. The three policies that finish `partial` still have `completed` 1 and `exhausted` 1. `ThroughputPolicy` has `completed` 0 and `exhausted` 2.

## Not a policy result

Nothing in this run trains or scores a learned policy. [ml/agents/](../../ml/agents/) contains the three baseline rules and nominal BOLA. [ml/training/](../../ml/training/) contains only optional reward clipping. [internal/abr/README.md](../../internal/abr/README.md) lists `ddqn.go` and `risk_aware.go` as planned files; neither file is in this tree. Risk-aware Double DQN remains a future experiment. The README's planned-evaluation table is a question list, not a result.

Do not read the sweep totals, the 187 passing tests, or the synthetic paired means as evidence that one controller stalls less or looks better than another.
