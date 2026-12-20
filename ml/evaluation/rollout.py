"""Run a single policy on a replayable S04 environment."""

from typing import Protocol

from ml.environments.abr import ABREnvironment, EpisodeResult, Observation


class Policy(Protocol):
    """The policy sees only the observation available before a request."""

    def reset(self) -> None: ...

    def select_action(self, observation: Observation) -> int: ...


def run_policy(env: ABREnvironment, policy: Policy) -> EpisodeResult:
    """Replay from the configured offset. Propagate errors without retrying."""
    observation = env.reset()
    policy.reset()
    while observation is not None:
        action = policy.select_action(observation)
        observation = env.step(action).observation
    return env.result()
