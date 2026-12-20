# GoStreamRL

**Trace-driven evaluation of adaptive bitrate streaming for video on demand**

## Abstract

GoStreamRL is a research prototype for studying how a video player should select the bitrate of its next segment under variable network throughput. The central question is whether a risk-aware Double DQN policy can reduce playback stalls on unseen network traces, and how much video quality it would sacrifice to do so.

The [verified simulator snapshot](https://github.com/LixusThinh/GoStreamRL/tree/c4eb8a649b8422c7ef037a8be36b22ca39ca691e) supports deterministic replay of a prescribed sequence of segment downloads. It records startup delay, buffer occupancy, intentional waiting and rebuffering, then computes a quality-of-experience (QoE) score. This snapshot establishes the measurement procedure. Policy training, comparative experiments and browser validation remain open.

## Reproducing the simulator checks

Use Git and Python 3.11. The Python simulator and its tests use only the standard library. The commands below select the reviewed S03 revision explicitly so that the procedure remains reproducible as the branches evolve.

```bash
git clone https://github.com/LixusThinh/GoStreamRL.git
cd GoStreamRL
git switch --detach c4eb8a649b8422c7ef037a8be36b22ca39ca691e
python -B scripts/check_s01.py
python -B scripts/check_s02.py
python -B scripts/check_s03.py
python -B -m unittest discover -s tests
```

The reference run used Python 3.11.9. All 105 unit tests and 32 fixture cases passed. The fixture checks and unit tests exercise overlapping behavior. These counts describe software verification and provide no estimate of policy performance.

| Component | Verified behavior | Fixtures |
| --- | --- | ---: |
| [Network clock](https://github.com/LixusThinh/GoStreamRL/blob/c4eb8a649b8422c7ef037a8be36b22ca39ca691e/ml/environments/trace_clock.py) | Partial intervals, outages and trace exhaustion | 6 |
| [Playback simulator](https://github.com/LixusThinh/GoStreamRL/blob/c4eb8a649b8422c7ef037a8be36b22ca39ca691e/ml/environments/playback.py) | Buffer capacity, startup, waiting, stalls and final playback | 12 |
| [QoE evaluation](https://github.com/LixusThinh/GoStreamRL/blob/c4eb8a649b8422c7ef037a8be36b22ca39ca691e/ml/evaluation/qoe.py) and [training reward](https://github.com/LixusThinh/GoStreamRL/blob/c4eb8a649b8422c7ef037a8be36b22ca39ca691e/ml/training/reward.py) | Segment scores, session aggregation and optional clipping | 14 |

## Worked example

Run the following Python code from the repository root at the revision above. A synthetic trace provides 1 Mbps for one second, goes offline for five seconds, then provides 1 Mbps for another second.

```python
from fractions import Fraction
from ml.environments.playback import simulate_playback
from ml.evaluation.qoe import evaluate_qoe
from ml.training.reward import training_reward

trace_mbps = [1, 0, 0, 0, 0, 0, 1]
segments = [(125_000, 1), (125_000, 2)]  # (bytes, seconds of media)
playback = simulate_playback(trace_mbps, segments)
score = evaluate_qoe(playback, [300, 300])  # nominal bitrates in kbps

assert playback.startup_s == 1
assert playback.rebuffer_s == 5
assert score.rebuffer_ratio == Fraction(5, 8)
assert score.total_qoe == -13.3
assert training_reward(score.steps[1].raw_reward, clip_abs=10) == -10.0
```

The first segment starts playing at second 1 and runs out at second 2. The second download finishes at second 7. Playback ends at second 9. The viewer therefore experiences five seconds of stalls during eight seconds of playback time, including stalls. Startup is reported separately. The example uses artificial byte sizes to isolate timing from the nominal bitrate labels.

## Measurement model

### Network and playback

Throughput sample $x_i$ applies to the interval $[i,i+1)$ in seconds. A rate of 1 Mbps delivers 125,000 bytes per second. The simulator integrates the available capacity until each sequential download finishes. It preserves fractional timestamps across requests using Python's `Fraction` type. A transfer that cannot finish within the trace raises `TraceExhausted`.

The player starts after the first download and plays at unit speed. Before each subsequent request, it waits if necessary to reserve space for the incoming segment in a finite buffer. The network clock advances during this wait. Buffered media can continue playing after the last trace sample.

### Quality of experience

The project uses a logarithmic bitrate utility in the tradition of adaptive streaming research [1]. Let $R_t$ denote the nominal bitrate of segment $t$ in kbps and $s_t$ its post-startup stall duration in seconds. The available rates are 300, 750, 1200, 1850, 2850 and 4300 kbps.

$$
q_t = \ln(R_t/300), \qquad
r_t = q_t - 2.66\,s_t - \lvert q_t - q_{t-1} \rvert.
$$

The first segment has zero switching penalty and zero post-startup stall time. The session score is $Q = \sum_{t=1}^{N} r_t$. The mean score $Q/N$ weights each segment equally. Comparisons therefore require the same video and segmentation. Nominal bitrate is a proxy for visual quality.

For media durations $d_t$, the rebuffering ratio is

$$
\rho = \frac{\sum_{t=1}^{N} s_t}{\sum_{t=1}^{N} d_t + \sum_{t=1}^{N} s_t}.
$$

Intentional waiting overlaps playback and contributes no additional time to the denominator. The evaluation always uses raw scores. The training interface preserves each score by default and supports optional symmetric clipping. In the example, clipping changes the training signal to −10 while the reported QoE remains −13.3.

## Planned evaluation

The next milestone is a stepwise environment in which a policy selects one representation per segment using only information available at decision time.

| Research question | Planned comparison | Outcomes |
| --- | --- | --- |
| How does a learned policy trade quality for continuity? | Double DQN [2] against throughput-based control, a linear buffer rule and BOLA [3] | Mean QoE per segment, mean bitrate, switching and rebuffering |
| Does risk filtering reduce severe stalls? | The same learned policy with and without the filter on paired sessions | Stall duration, rebuffering ratio and change in quality |
| How closely does simulated playback match a browser? | Matched MPEG-DASH sessions in the simulator and a dash.js player | Startup delay, stall timing and bitrate trajectories |

Split traces by source before training. Evaluate each policy on the same video, trace and starting offset. Record seeds, configuration, revision and trace provenance. Keep simulator measurements and browser observations separate. The [dataset conventions](datasets/README.md) and [experiment records](experiments/README.md) describe the project’s data-handling rules.

## Implementation scope

Python implements the simulator and scoring functions. The [Go server](cmd/server/main.go) currently exposes a health check. With Go 1.22 or later, run `go test ./...` and `go run ./cmd/server`, then request [GET /healthz](http://127.0.0.1:8080/healthz). Go policy inference, MPEG-DASH delivery and the TypeScript player are planned components.

For development, use [develop](https://github.com/LixusThinh/GoStreamRL/tree/develop) as the integration branch. The [session specifications](docs/sessions/), [review records](https://github.com/LixusThinh/GoStreamRL/blob/c4eb8a649b8422c7ef037a8be36b22ca39ca691e/docs/reports/CODEX.md) and [contribution rules](AGENT.md) are maintained in Vietnamese.

## References

1. H. Mao, R. Netravali, and M. Alizadeh (2017). [Neural Adaptive Video Streaming with Pensieve](https://doi.org/10.1145/3098822.3098843). *ACM SIGCOMM*.
2. H. van Hasselt, A. Guez, and D. Silver (2015). [Deep Reinforcement Learning with Double Q-learning](https://arxiv.org/abs/1509.06461). *arXiv:1509.06461*.
3. K. Spiteri, R. Urgaonkar, and R. K. Sitaraman (2016). [BOLA: Near-Optimal Bitrate Adaptation for Online Videos](https://arxiv.org/abs/1601.06748). *arXiv:1601.06748*.
