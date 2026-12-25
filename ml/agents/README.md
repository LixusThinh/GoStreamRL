# Double DQN for the ABR simulator

The optional CPU agent in [ddqn.py](ddqn.py) uses PyTorch. The simulator and baseline policies remain usable with Python 3.11 alone. The development environment has Python 3.11.9 and PyTorch 2.14.1+cu130. No GPU is required.

Run these checks from the repository root in an environment with PyTorch.

```sh
python -B -m unittest -v tests.test_ddqn
python -B scripts/check_s16.py
```

## One synthetic episode

```python
from ml.agents.ddqn import DoubleDQN
from ml.environments.rl import RLABREnvironment

agent = DoubleDQN(seed=17, batch_size=2)
sizes = (150000, 375000, 600000, 925000, 1425000, 2150000)
env = RLABREnvironment([8] * 20, [(sizes, 4)] * 4)
state = env.reset()
while state is not None:
    action = agent.select_action(state, epsilon=0.1)
    step = env.step(action)
    if agent.observe(state, action, step):
        agent.learn()
    state = step.state
if step.terminated:
    print(env.result().qoe.mean_qoe)
else:
    print("Trace exhausted at segment", step.segment_index)
```

The online network selects the next action. The frozen target network estimates its value. A completed final segment contributes its reward alone. If network samples run out, the attempted action has no observed reward or next state. The agent skips that attempt and retains earlier observations.

Record truncations separately. Skipping missing outcomes can bias learning when the chosen bitrate affects whether a segment completes. The synthetic checks establish implementation behavior only. A training protocol and held-out evaluation are still needed.
