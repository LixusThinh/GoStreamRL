"""CPU Double DQN agent for the S15 RL ABR environment (optional PyTorch)."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator, Sequence
import math
import random
from typing import NamedTuple, overload

import torch
from torch import nn
import torch.nn.functional as F

from ml.environments.rl import ACTIONS_KBPS, RLStep, STATE_DIM

__all__ = ["ACTION_DIM", "DoubleDQN", "ReplayBuffer", "STATE_DIM", "Transition"]

ACTION_DIM = len(ACTIONS_KBPS)
_CPU = torch.device("cpu")
_FLOAT32_MAX = float(torch.finfo(torch.float32).max)
_MAX_SEED = (1 << 63) - 1


class Transition(NamedTuple):
    """Immutable transition stored in the FIFO replay buffer."""

    state: tuple[float, ...]
    action: int
    reward: float
    next_state: tuple[float, ...] | None
    terminated: bool


class ReplayBuffer(Sequence[Transition]):
    """Read-only sequence view over a bounded FIFO deque of transitions."""

    def __init__(self, capacity: int) -> None:
        self._items: deque[Transition] = deque(maxlen=capacity)

    def _append(self, item: Transition) -> None:
        self._items.append(item)

    def __len__(self) -> int:
        return len(self._items)

    @overload
    def __getitem__(self, index: int) -> Transition: ...

    @overload
    def __getitem__(self, index: slice) -> tuple[Transition, ...]: ...

    def __getitem__(self, index: int | slice) -> Transition | tuple[Transition, ...]:
        if isinstance(index, slice):
            return tuple(self._items)[index]
        return self._items[index]

    def __iter__(self) -> Iterator[Transition]:
        return iter(self._items)


def _validate_int(value: object, name: str, *, minimum: int, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an int, not bool")
    if value < minimum or (maximum is not None and value > maximum):
        raise ValueError(f"{name} out of valid range")
    return value


def _validate_finite_float(value: object, name: str, *, float32: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be an int or float, not bool")
    try:
        result = float(value)
    except (OverflowError, ValueError) as exc:
        raise ValueError(f"{name} must be representable as a finite float") from exc
    if not math.isfinite(result) or (float32 and abs(result) > _FLOAT32_MAX):
        raise ValueError(f"{name} must be finite")
    return result


def _validate_state(state: object, name: str) -> tuple[float, ...]:
    if not isinstance(state, Sequence) or isinstance(state, (str, bytes, bytearray)):
        raise ValueError(f"{name} must be a sequence of {STATE_DIM} finite float32 values")
    if len(state) != STATE_DIM:
        raise ValueError(f"{name} must have length {STATE_DIM}")
    return tuple(_validate_finite_float(x, f"{name}[{i}]", float32=True) for i, x in enumerate(state))


def _validate_action(action: object) -> int:
    return _validate_int(action, "action", minimum=0, maximum=ACTION_DIM - 1)


def _build_q_network() -> nn.Sequential:
    # Build on meta first so PyTorch's default Linear reset_parameters never mutates global RNG.
    return nn.Sequential(
        nn.Linear(STATE_DIM, 64, device="meta", dtype=torch.float32),
        nn.ReLU(),
        nn.Linear(64, 64, device="meta", dtype=torch.float32),
        nn.ReLU(),
        nn.Linear(64, ACTION_DIM, device="meta", dtype=torch.float32),
    ).to_empty(device=_CPU)


def _init_network(network: nn.Sequential, generator: torch.Generator) -> None:
    with torch.no_grad():
        for module in network:
            if isinstance(module, nn.Linear):
                nn.init.kaiming_uniform_(module.weight, a=math.sqrt(5), generator=generator)
                fan_in, _ = nn.init._calculate_fan_in_and_fan_out(module.weight)
                bound = 1.0 / math.sqrt(fan_in) if fan_in > 0 else 0.0
                module.bias.uniform_(-bound, bound, generator=generator)


class DoubleDQN:
    """Double DQN agent with isolated local RNG, FIFO replay, and CPU float32 MLPs."""

    def __init__(
        self,
        *,
        seed: int = 0,
        gamma: int | float = 0.99,
        lr: int | float = 0.001,
        capacity: int = 10000,
        batch_size: int = 32,
        target_interval: int = 100,
    ) -> None:
        self._seed = _validate_int(seed, "seed", minimum=0, maximum=_MAX_SEED)
        self._gamma = _validate_finite_float(gamma, "gamma", float32=True)
        if not 0.0 <= self._gamma <= 1.0:
            raise ValueError("gamma must be in [0, 1]")
        self._lr = _validate_finite_float(lr, "lr")
        if self._lr <= 0.0:
            raise ValueError("lr must be positive")
        self._capacity = _validate_int(capacity, "capacity", minimum=1)
        self._batch_size = _validate_int(
            batch_size, "batch_size", minimum=1, maximum=self._capacity
        )
        self._target_interval = _validate_int(target_interval, "target_interval", minimum=1)

        self._rng = random.Random(self._seed)
        self._torch_gen = torch.Generator(device=_CPU)
        self._torch_gen.manual_seed(self._seed)

        self.online = _build_q_network()
        _init_network(self.online, self._torch_gen)
        self.target = _build_q_network()
        self._sync_target()

        self.optimizer = torch.optim.Adam(self.online.parameters(), lr=self._lr)
        self._replay = ReplayBuffer(self._capacity)
        self._updates = 0

    @property
    def replay(self) -> ReplayBuffer:
        """Read-only view of stored immutable FIFO transitions."""
        return self._replay

    @property
    def updates(self) -> int:
        """Number of completed optimizer updates."""
        return self._updates

    def _sync_target(self) -> None:
        with torch.no_grad():
            self.target.load_state_dict(self.online.state_dict())
        self.target.eval()
        for param in self.target.parameters():
            param.requires_grad_(False)

    def select_action(self, state: Sequence[int | float], epsilon: int | float = 0.0) -> int:
        """Select an action index in ``0..5`` using epsilon-greedy over S15 state."""
        state_t = _validate_state(state, "state")
        eps = _validate_finite_float(epsilon, "epsilon")
        if not 0.0 <= eps <= 1.0:
            raise ValueError("epsilon must be in [0, 1]")

        if eps > 0.0 and self._rng.random() < eps:
            return self._rng.randrange(ACTION_DIM)

        x = torch.tensor(state_t, dtype=torch.float32, device=_CPU).unsqueeze(0)
        with torch.no_grad():
            q_values = self.online(x).squeeze(0)
        if not bool(torch.isfinite(q_values).all()):
            raise ValueError("online network produced non-finite Q-values")
        return int(torch.argmax(q_values).item())

    def observe(self, state: Sequence[int | float], action: int, step: RLStep) -> bool:
        """Validate and store a non-truncated S15 transition; ignore valid truncations."""
        state_t = _validate_state(state, "state")
        action_i = _validate_action(action)
        if not isinstance(step, RLStep):
            raise ValueError("step must be an RLStep")
        if type(step.terminated) is not bool or type(step.truncated) is not bool:
            raise ValueError("step.terminated and step.truncated must be bool")
        if step.terminated and step.truncated:
            raise ValueError("step cannot be both terminated and truncated")
        _validate_int(step.segment_index, "step.segment_index", minimum=0)

        if step.truncated:
            if step.state is not None or step.reward is not None or step.raw_qoe is not None:
                raise ValueError("truncated S15 step must have state=reward=raw_qoe=None")
            return False

        reward_f = _validate_finite_float(step.reward, "step.reward", float32=True)
        if step.terminated:
            if step.state is not None:
                raise ValueError("terminated step must have state=None")
            next_state_t: tuple[float, ...] | None = None
        else:
            next_state_t = _validate_state(step.state, "step.state")

        self._replay._append(
            Transition(
                state=state_t,
                action=action_i,
                reward=reward_f,
                next_state=next_state_t,
                terminated=step.terminated,
            )
        )
        return True

    def learn(self) -> float | None:
        """Sample a batch without replacement, run one Double DQN step, return pre-update loss."""
        if len(self._replay) < self._batch_size:
            return None

        batch = self._rng.sample(self._replay, self._batch_size)
        states = torch.tensor([t.state for t in batch], dtype=torch.float32, device=_CPU)
        actions = torch.tensor([t.action for t in batch], dtype=torch.int64, device=_CPU).unsqueeze(1)
        rewards = torch.tensor([t.reward for t in batch], dtype=torch.float32, device=_CPU)
        terminated = torch.tensor([t.terminated for t in batch], dtype=torch.bool, device=_CPU)

        td_targets = rewards.clone()
        non_terminal = ~terminated
        if bool(non_terminal.any()):
            next_states = torch.tensor(
                [t.next_state for t in batch if not t.terminated],
                dtype=torch.float32,
                device=_CPU,
            )
            with torch.no_grad():
                next_actions = self.online(next_states).argmax(dim=1, keepdim=True)
                next_q = self.target(next_states).gather(1, next_actions).squeeze(1)
                td_targets[non_terminal] = rewards[non_terminal] + self._gamma * next_q

        q_values = self.online(states).gather(1, actions).squeeze(1)
        loss = F.smooth_l1_loss(q_values, td_targets, reduction="mean")
        loss_value = float(loss.item())
        if not math.isfinite(loss_value):
            self.optimizer.zero_grad(set_to_none=True)
            raise ValueError("non-finite loss")

        self.optimizer.zero_grad(set_to_none=True)
        loss.backward()
        if any(
            param.grad is not None and not bool(torch.isfinite(param.grad).all())
            for param in self.online.parameters()
        ):
            self.optimizer.zero_grad(set_to_none=True)
            raise ValueError("non-finite gradient")

        self.optimizer.step()
        self._updates += 1
        if self._updates % self._target_interval == 0:
            self._sync_target()
        return loss_value
