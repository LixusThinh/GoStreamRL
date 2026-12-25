"""CPU-only numerical checks for the optional Double DQN agent (requires torch)."""
from math import isclose
from pathlib import Path
import random
import sys

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml.agents.ddqn import DoubleDQN
from ml.environments.rl import RLABREnvironment, RLStep


def check(ok, message):
    if not ok:
        raise AssertionError(message)


def parameters(model):
    return torch.cat([p.detach().flatten() for p in model.parameters()])


def main():
    rng, py = torch.get_rng_state(), random.getstate()
    agent = DoubleDQN(seed=17, gamma=0.5, capacity=2, batch_size=2, target_interval=2)
    check(torch.equal(rng, torch.get_rng_state()) and py == random.getstate(), "global seed")
    # State-dependent greedy actions. Online picks 0 now and 2 next.
    # Target prefers 4 but its value for action 2 at the next state is 6.
    with torch.no_grad():
        for model in (agent.online, agent.target):
            for parameter in model.parameters():
                parameter.zero_()
            model[0].weight[0, 0] = 1
            model[2].weight[0, 0] = 1
        agent.online[4].bias[0] = 1
        agent.online[4].weight[2, 0] = 2
        agent.target[4].bias[4] = 50
        agent.target[4].weight[2, 0] = 6
    x = (0.0,) * 11
    y = (1.0,) + x[1:]
    target = parameters(agent.target)
    check((agent.select_action(x), agent.select_action(y)) == (0, 2), "greedy")
    check(agent.observe(x, 1, RLStep(y, -0.5, -9.0, False, False, 0)), "observe")
    check(agent.learn() is None and agent.updates == 0, "warmup")
    check(agent.observe(y, 3, RLStep(None, 0.5, 9.0, True, False, 1)), "terminal")
    saved = tuple(agent.replay)
    check(not agent.observe(x, 0, RLStep(None, None, None, False, True, 0)), "truncation")
    check(saved == tuple(agent.replay), "replay modified")
    # Errors 2.5 and 0.5 yield Huber losses 2 and 0.125.
    loss = agent.learn()
    check(isclose(loss, 1.0625, abs_tol=1e-6), loss)
    check(torch.equal(target, parameters(agent.target)), "early sync")
    check(all(p.grad is None and not p.requires_grad for p in agent.target.parameters()), "grad")
    check(agent.online[4].bias[1].item() > 0 and agent.online[4].bias[3].item() > 0, "update")
    agent.learn()
    check(agent.updates == 2 and torch.equal(parameters(agent.online), parameters(agent.target)),
          "target sync")
    env = RLABREnvironment([1] * 12, [([125000] * 6, 2)] * 4, clip_abs=0.5)
    for _ in range(4):
        state = env.state
        action = agent.select_action(state, epsilon=0.2)
        check(agent.observe(state, action, env.step(action)), "S15 observe")
        agent.learn()
    check(env.state is None and len(agent.replay) == 2 and agent.updates == 6, "S15 episode")
    check(torch.equal(rng, torch.get_rng_state()) and py == random.getstate(), "global RNG")
    print("PASS Double DQN loss, truncation, target sync, RNG and S15 integration")


if __name__ == "__main__":
    main()
