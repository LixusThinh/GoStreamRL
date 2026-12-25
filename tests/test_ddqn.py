"""Synthetic unit tests for S16 Double DQN agent."""

from __future__ import annotations

import inspect
import math
import random
import unittest

from ml.environments.rl import RLABREnvironment, RLStep, STATE_DIM

try:
    import torch
    from torch import nn
except ImportError:  # pragma: no cover - optional PyTorch dependency
    torch = None
    nn = None

if torch is not None:
    from ml.agents.ddqn import ACTION_DIM, DoubleDQN, Transition


def _state(base: float = 0.0) -> tuple[float, ...]:
    return tuple(base + 0.05 * i for i in range(STATE_DIM))


def _set_constant_q(network: nn.Sequential, values: list[float]) -> None:
    """Zero all weights/hidden biases and set final layer bias to exact Q-values."""
    with torch.no_grad():
        linears = [m for m in network if isinstance(m, nn.Linear)]
        for layer in linears:
            layer.weight.zero_()
            layer.bias.zero_()
        linears[-1].bias.copy_(torch.tensor(values, dtype=torch.float32))


def _smooth_l1(q: float, target: float) -> float:
    diff = abs(q - target)
    return 0.5 * diff * diff if diff < 1.0 else diff - 0.5


@unittest.skipIf(torch is None, "PyTorch is not installed")
class TestDoubleDQN(unittest.TestCase):
    """Contract and numerical tests for S16 DoubleDQN."""

    def test_signature_architecture_device_dtype_and_optimizer(self) -> None:
        sig = inspect.signature(DoubleDQN.__init__)
        params = list(sig.parameters.values())[1:]
        expected = [
            ("seed", 0),
            ("gamma", 0.99),
            ("lr", 0.001),
            ("capacity", 10000),
            ("batch_size", 32),
            ("target_interval", 100),
        ]
        self.assertEqual([(p.name, p.default) for p in params], expected)
        for param in params:
            self.assertEqual(param.kind, inspect.Parameter.KEYWORD_ONLY)
        with self.assertRaises(TypeError):
            DoubleDQN(0)  # type: ignore[misc]

        agent = DoubleDQN(seed=7)
        self.assertEqual(len(agent.replay), 0)
        self.assertEqual(agent.updates, 0)
        self.assertIsNone(agent.learn())

        for net in (agent.online, agent.target):
            self.assertIsInstance(net, nn.Sequential)
            layers = list(net)
            self.assertEqual(len(layers), 5)
            self.assertIsInstance(layers[0], nn.Linear)
            self.assertEqual((layers[0].in_features, layers[0].out_features), (11, 64))
            self.assertIsInstance(layers[1], nn.ReLU)
            self.assertIsInstance(layers[2], nn.Linear)
            self.assertEqual((layers[2].in_features, layers[2].out_features), (64, 64))
            self.assertIsInstance(layers[3], nn.ReLU)
            self.assertIsInstance(layers[4], nn.Linear)
            self.assertEqual((layers[4].in_features, layers[4].out_features), (64, 6))
            for param in net.parameters():
                self.assertEqual(param.device.type, "cpu")
                self.assertEqual(param.dtype, torch.float32)

        self.assertFalse(agent.target.training)
        self.assertTrue(all(p.requires_grad for p in agent.online.parameters()))
        self.assertTrue(all(not p.requires_grad for p in agent.target.parameters()))

        # Identical initial weights, independent storage.
        for online_p, target_p in zip(
            agent.online.parameters(), agent.target.parameters(), strict=True
        ):
            self.assertTrue(torch.equal(online_p, target_p))
            self.assertNotEqual(online_p.data_ptr(), target_p.data_ptr())

        with torch.no_grad():
            first_online = next(agent.online.parameters())
            first_target = next(agent.target.parameters())
            original = first_target.clone()
            first_online.add_(1.0)
            self.assertTrue(torch.equal(first_target, original))

        # Optimizer is Adam on online parameters only.
        self.assertIsInstance(agent.optimizer, torch.optim.Adam)
        opt_param_ids = {id(p) for g in agent.optimizer.param_groups for p in g["params"]}
        online_ids = {id(p) for p in agent.online.parameters()}
        target_ids = {id(p) for p in agent.target.parameters()}
        self.assertEqual(opt_param_ids, online_ids)
        self.assertTrue(opt_param_ids.isdisjoint(target_ids))

    def test_select_action_ties_epsilon_and_greedy_preserves_rng(self) -> None:
        a = DoubleDQN(seed=13)
        b = DoubleDQN(seed=13)
        _set_constant_q(a.online, [1.0, 5.0, 5.0, 2.0, 5.0, 0.0])
        _set_constant_q(b.online, [1.0, 5.0, 5.0, 2.0, 5.0, 0.0])

        s = _state(0.1)
        choice = a.select_action(s, epsilon=0.0)
        self.assertIs(type(choice), int)
        self.assertEqual(choice, 1)

        # Many greedy calls must not consume local RNG.
        for _ in range(25):
            self.assertEqual(a.select_action(s), 1)

        seq_a = [a.select_action(s, epsilon=0.5) for _ in range(30)]
        seq_b = [b.select_action(s, epsilon=0.5) for _ in range(30)]
        self.assertEqual(seq_a, seq_b)

        # All-equal tie selects index 0.
        _set_constant_q(a.online, [0.0] * ACTION_DIM)
        self.assertEqual(a.select_action(s, epsilon=0.0), 0)

        # epsilon=1.0 explores multiple actions within 0..5.
        explored = {a.select_action(s, epsilon=1.0) for _ in range(80)}
        self.assertTrue(explored.issubset(set(range(ACTION_DIM))))
        self.assertGreater(len(explored), 1)

    def test_double_dqn_online_argmax_vs_target_max_and_clipped_reward(self) -> None:
        agent = DoubleDQN(seed=1, gamma=0.5, lr=0.05, capacity=4, batch_size=1, target_interval=10)
        # online argmax = 1 (tie between 1 and 3 -> smallest index 1);
        # target[1] = 2.0 while target.max() = 20.0 at action 2 and target[3] = 14.0.
        _set_constant_q(agent.online, [0.0, 10.0, 5.0, 10.0, 0.0, 0.0])
        _set_constant_q(agent.target, [0.0, 2.0, 20.0, 14.0, 0.0, 0.0])
        target_before = [p.clone() for p in agent.target.parameters()]

        s0, s1 = _state(0.0), _state(1.0)
        # raw_qoe intentionally differs drastically from clipped reward (1.0).
        step = RLStep(
            state=s1, reward=1.0, raw_qoe=999.0, terminated=False, truncated=False, segment_index=0
        )
        self.assertTrue(agent.observe(s0, 0, step))

        loss = agent.learn()
        self.assertIs(type(loss), float)
        # Double DQN TD target = 1.0 + 0.5 * target[1] = 2.0 -> smooth_l1(0.0, 2.0) = 1.5
        # (Standard DQN would give 1.0 + 0.5 * 20.0 = 11.0 -> loss 10.5;
        #  tie-breaking to index 3 would give 1.0 + 0.5 * 14.0 = 8.0 -> loss 7.5.)
        expected_loss = _smooth_l1(0.0, 2.0)
        self.assertAlmostEqual(loss, expected_loss, places=6)
        self.assertEqual(agent.updates, 1)

        # Post-update loss on the same transition decreases; target has no grads and did not move.
        with torch.no_grad():
            q_after = agent.online(torch.tensor(s0, dtype=torch.float32).unsqueeze(0))[0, 0].item()
            post_loss = _smooth_l1(q_after, 2.0)
        self.assertLess(post_loss, expected_loss)
        for before, param in zip(target_before, agent.target.parameters(), strict=True):
            self.assertIsNone(param.grad)
            self.assertTrue(torch.equal(before, param))

    def test_terminal_transition_uses_reward_only(self) -> None:
        agent = DoubleDQN(seed=2, gamma=0.99, lr=0.05, capacity=4, batch_size=1, target_interval=10)
        _set_constant_q(agent.online, [0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
        _set_constant_q(agent.target, [50.0, 60.0, 70.0, 80.0, 90.0, 100.0])

        step = RLStep(
            state=None, reward=0.5, raw_qoe=-500.0, terminated=True, truncated=False, segment_index=5
        )
        self.assertTrue(agent.observe(_state(0.2), 2, step))
        loss = agent.learn()
        self.assertIs(type(loss), float)
        # Terminal target is exactly reward=0.5 (quadratic smooth L1 = 0.5 * 0.5^2 = 0.125).
        self.assertAlmostEqual(loss, _smooth_l1(0.0, 0.5), places=6)

    def test_target_sync_interval_and_non_finite_loss_guard(self) -> None:
        agent = DoubleDQN(seed=3, gamma=0.9, lr=0.01, capacity=8, batch_size=2, target_interval=3)
        initial_target = [p.clone() for p in agent.target.parameters()]
        for i in range(4):
            self.assertTrue(
                agent.observe(
                    _state(0.1 * i),
                    i % ACTION_DIM,
                    RLStep(
                        state=_state(0.1 * (i + 1)),
                        reward=1.0 + i,
                        raw_qoe=1.0 + i,
                        terminated=False,
                        truncated=False,
                        segment_index=i,
                    ),
                )
            )

        # Updates 1 and 2 must NOT sync target.
        for expected_updates in (1, 2):
            loss = agent.learn()
            self.assertIsNotNone(loss)
            self.assertEqual(agent.updates, expected_updates)
            self.assertTrue(
                all(torch.equal(a, b) for a, b in zip(initial_target, agent.target.parameters(), strict=True))
            )
            self.assertFalse(
                all(
                    torch.equal(a, b)
                    for a, b in zip(agent.online.parameters(), agent.target.parameters(), strict=True)
                )
            )

        # Update 3 MUST sync target and keep it eval + frozen + independent.
        agent.learn()
        self.assertEqual(agent.updates, 3)
        self.assertFalse(agent.target.training)
        self.assertTrue(all(not p.requires_grad for p in agent.target.parameters()))
        for op, tp in zip(agent.online.parameters(), agent.target.parameters(), strict=True):
            self.assertTrue(torch.equal(op, tp))
            self.assertNotEqual(op.data_ptr(), tp.data_ptr())

        # Update 4 diverges again; update 6 syncs again.
        agent.learn()
        self.assertEqual(agent.updates, 4)
        self.assertFalse(
            all(
                torch.equal(a, b)
                for a, b in zip(agent.online.parameters(), agent.target.parameters(), strict=True)
            )
        )
        agent.learn()
        agent.learn()
        self.assertEqual(agent.updates, 6)
        self.assertTrue(
            all(
                torch.equal(a, b)
                for a, b in zip(agent.online.parameters(), agent.target.parameters(), strict=True)
            )
        )

        # Non-finite loss must abort without updating online, updates count, or target.
        for bad_val in (float("nan"), float("inf")):
            guarded = DoubleDQN(seed=9, capacity=4, batch_size=1, target_interval=1)
            guarded.observe(
                _state(0.0),
                0,
                RLStep(
                    state=None,
                    reward=1.0,
                    raw_qoe=1.0,
                    terminated=True,
                    truncated=False,
                    segment_index=0,
                ),
            )
            with torch.no_grad():
                list(guarded.online)[-1].bias[0] = bad_val
            online_before = [p.clone() for p in guarded.online.parameters()]
            target_before = [p.clone() for p in guarded.target.parameters()]
            with self.assertRaises(ValueError):
                guarded.learn()
            self.assertEqual(guarded.updates, 0)
            for before, after in zip(online_before, guarded.online.parameters(), strict=True):
                self.assertTrue(torch.equal(torch.isnan(before), torch.isnan(after)))
                finite_mask = torch.isfinite(before)
                self.assertTrue(torch.equal(before[finite_mask], after[finite_mask]))
            for before, after in zip(target_before, guarded.target.parameters(), strict=True):
                self.assertTrue(torch.equal(before, after))

    def test_seed_reproducibility_and_global_rng_isolation(self) -> None:
        random.seed(12345)
        torch.manual_seed(67890)
        py_state_before = random.getstate()
        torch_state_before = torch.get_rng_state().clone()

        def run(seed: int) -> tuple[list[int], list[float], list[torch.Tensor]]:
            agent = DoubleDQN(seed=seed, capacity=10, batch_size=3, target_interval=2)
            actions = []
            for i in range(6):
                s = _state(0.2 * i)
                a = agent.select_action(s, epsilon=0.4)
                actions.append(a)
                agent.observe(
                    s,
                    a,
                    RLStep(
                        state=_state(0.2 * (i + 1)),
                        reward=0.5 * i,
                        raw_qoe=0.5 * i,
                        terminated=False,
                        truncated=False,
                        segment_index=i,
                    ),
                )
            losses = [agent.learn() for _ in range(3)]
            weights = [p.clone() for p in agent.online.parameters()]
            return actions, losses, weights

        a1, l1, w1 = run(42)
        a2, l2, w2 = run(42)
        _, _, w3 = run(43)

        self.assertEqual(a1, a2)
        self.assertEqual(l1, l2)
        for p1, p2 in zip(w1, w2, strict=True):
            self.assertTrue(torch.equal(p1, p2))
        self.assertFalse(all(torch.equal(p1, p3) for p1, p3 in zip(w1, w3, strict=True)))

        # Global Python and PyTorch RNG states must remain untouched.
        self.assertEqual(random.getstate(), py_state_before)
        self.assertTrue(torch.equal(torch.get_rng_state(), torch_state_before))

    def test_replay_fifo_immutability_and_sampling_without_replacement(self) -> None:
        agent = DoubleDQN(seed=5, gamma=0.0, lr=0.001, capacity=3, batch_size=3, target_interval=10)
        _set_constant_q(agent.online, [0.0] * ACTION_DIM)
        _set_constant_q(agent.target, [0.0] * ACTION_DIM)

        # Mutating caller lists after observe must not affect stored immutable transitions.
        s0_list = list(_state(0.0))
        s1_list = list(_state(1.0))
        self.assertTrue(
            agent.observe(
                s0_list,
                0,
                RLStep(
                    state=s1_list,
                    reward=10.0,
                    raw_qoe=10.0,
                    terminated=False,
                    truncated=False,
                    segment_index=0,
                ),
            )
        )
        s0_list[0] = -999.0
        s1_list[0] = -999.0
        stored = agent.replay[0]
        self.assertIsInstance(stored, Transition)
        self.assertEqual(stored, (_state(0.0), 0, 10.0, _state(1.0), False))
        with self.assertRaises(TypeError):
            stored[0][0] = 1.0  # type: ignore[index]

        # FIFO capacity=3 evicts the oldest transition (reward 10.0) when 4th is added.
        for idx, rew in ((1, 0.2), (2, 0.4), (3, 0.8)):
            self.assertTrue(
                agent.observe(
                    _state(float(idx)),
                    idx % ACTION_DIM,
                    RLStep(
                        state=None,
                        reward=rew,
                        raw_qoe=rew,
                        terminated=True,
                        truncated=False,
                        segment_index=idx,
                    ),
                )
            )
        self.assertEqual(len(agent.replay), 3)
        self.assertEqual([t.reward for t in agent.replay], [0.2, 0.4, 0.8])

        # With batch_size == len(replay) == 3, sampling without replacement must pick all 3 once.
        expected_mean = sum(_smooth_l1(0.0, r) for r in (0.2, 0.4, 0.8)) / 3.0
        loss = agent.learn()
        self.assertIsNotNone(loss)
        self.assertAlmostEqual(loss, expected_mean, places=6)

    def test_s15_integration_and_truncation_handling(self) -> None:
        # Episode 1: normal completion with reward clipping (reward != raw_qoe).
        segments = [([150_000, 375_000, 600_000, 925_000, 1_425_000, 2_150_000], 4)] * 3
        env_ok = RLABREnvironment([20.0] * 10, segments, capacity_s=30, clip_abs=0.5)
        agent = DoubleDQN(seed=11, capacity=20, batch_size=2, target_interval=2)

        observed_steps = 0
        while env_ok.state is not None:
            s = env_ok.state
            a = agent.select_action(s, epsilon=0.2)
            step = env_ok.step(a)
            self.assertTrue(agent.observe(s, a, step))
            observed_steps += 1
            self.assertEqual(agent.replay[-1].reward, step.reward)
            if step.terminated:
                self.assertIsNone(agent.replay[-1].next_state)
                self.assertTrue(agent.replay[-1].terminated)
            else:
                self.assertEqual(agent.replay[-1].next_state, step.state)
                self.assertFalse(agent.replay[-1].terminated)
        self.assertEqual(observed_steps, 3)
        self.assertEqual(len(agent.replay), 3)
        self.assertTrue(any(not math.isclose(t.reward, 0.0) for t in agent.replay))

        # Episode 2: truncates mid-episode via TraceExhausted.
        env_trunc = RLABREnvironment([0.5, 0.5], segments, capacity_s=30, clip_abs=1.0)
        s_trunc = env_trunc.state
        assert s_trunc is not None
        step_trunc = env_trunc.step(5)
        self.assertTrue(step_trunc.truncated)
        self.assertFalse(step_trunc.terminated)

        snapshot_before = list(agent.replay)
        self.assertFalse(agent.observe(s_trunc, 5, step_trunc))
        self.assertEqual(list(agent.replay), snapshot_before)

        loss = agent.learn()
        self.assertIs(type(loss), float)
        self.assertTrue(math.isfinite(loss))
        self.assertEqual(agent.updates, 1)

    def test_invalid_configs_inputs_and_replay_atomicity(self) -> None:
        bad_configs = [
            {"seed": True},
            {"seed": -1},
            {"seed": 1.5},
            {"gamma": True},
            {"gamma": -0.01},
            {"gamma": 1.01},
            {"gamma": float("nan")},
            {"lr": False},
            {"lr": 0.0},
            {"lr": -0.001},
            {"lr": float("inf")},
            {"capacity": True},
            {"capacity": 0},
            {"batch_size": True},
            {"batch_size": 0},
            {"capacity": 4, "batch_size": 5},
            {"target_interval": False},
            {"target_interval": 0},
        ]
        for kwargs in bad_configs:
            with self.subTest(config=kwargs):
                with self.assertRaises(ValueError):
                    DoubleDQN(**kwargs)

        agent = DoubleDQN(seed=0, capacity=2, batch_size=2, target_interval=5)
        valid_s = _state(0.0)
        valid_next = _state(0.5)
        valid_step = RLStep(
            state=valid_next, reward=1.0, raw_qoe=1.0, terminated=False, truncated=False, segment_index=0
        )

        # Invalid select_action inputs (must not consume RNG).
        agent_ref = DoubleDQN(seed=0, capacity=2, batch_size=2, target_interval=5)
        bad_states = [
            None,
            "01234567890",
            {i: 0.0 for i in range(STATE_DIM)},
            (0.0,) * 10,
            (0.0,) * 12,
            (True,) + (0.0,) * 10,
            (float("nan"),) + (0.0,) * 10,
            (float("inf"),) + (0.0,) * 10,
            (1e39,) + (0.0,) * 10,
        ]
        for bad_s in bad_states:
            with self.subTest(bad_state=bad_s):
                with self.assertRaises(ValueError):
                    agent.select_action(bad_s)  # type: ignore[arg-type]
        for bad_eps in (True, -0.1, 1.1, float("nan"), float("inf"), "0.1"):
            with self.subTest(bad_eps=bad_eps):
                with self.assertRaises(ValueError):
                    agent.select_action(valid_s, epsilon=bad_eps)  # type: ignore[arg-type]
        self.assertEqual(
            [agent.select_action(valid_s, epsilon=0.5) for _ in range(10)],
            [agent_ref.select_action(valid_s, epsilon=0.5) for _ in range(10)],
        )

        # Fill replay to capacity=2 and verify invalid observe calls leave replay untouched.
        self.assertTrue(agent.observe(valid_s, 0, valid_step))
        self.assertTrue(
            agent.observe(
                valid_next,
                1,
                RLStep(
                    state=None, reward=2.0, raw_qoe=2.0, terminated=True, truncated=False, segment_index=1
                ),
            )
        )
        snapshot = list(agent.replay)

        invalid_observe_calls = [
            ((float("nan"),) + (0.0,) * 10, 0, valid_step),
            ((1e39,) + (0.0,) * 10, 0, valid_step),
            (valid_s, True, valid_step),
            (valid_s, False, valid_step),
            (valid_s, -1, valid_step),
            (valid_s, 6, valid_step),
            (valid_s, 1.0, valid_step),
            (valid_s, 0, "not-an-rlstep"),
            (valid_s, 0, RLStep(valid_next, 1.0, 1.0, 0, False, 0)),  # type: ignore[arg-type]
            (valid_s, 0, RLStep(valid_next, 1.0, 1.0, False, 0, 0)),  # type: ignore[arg-type]
            (valid_s, 0, RLStep(None, 1.0, 1.0, True, True, 0)),
            (valid_s, 0, RLStep(valid_next, 1.0, 1.0, False, False, -1)),
            (valid_s, 0, RLStep(valid_next, 1.0, 1.0, False, False, True)),  # type: ignore[arg-type]
            (valid_s, 0, RLStep(valid_next, None, None, False, True, 0)),
            (valid_s, 0, RLStep(None, 0.0, None, False, True, 0)),
            (valid_s, 0, RLStep(None, None, 0.0, False, True, 0)),
            (valid_s, 0, RLStep(valid_next, 1.0, 1.0, True, False, 0)),
            (valid_s, 0, RLStep(None, 1.0, 1.0, False, False, 0)),
            (valid_s, 0, RLStep(valid_next, None, 1.0, False, False, 0)),
            (valid_s, 0, RLStep(valid_next, True, 1.0, False, False, 0)),  # type: ignore[arg-type]
            (valid_s, 0, RLStep(valid_next, float("nan"), 1.0, False, False, 0)),
            (valid_s, 0, RLStep(valid_next, 1e39, 1.0, False, False, 0)),
            (valid_s, 0, RLStep((1e39,) + (0.0,) * 10, 1.0, 1.0, False, False, 0)),
            (valid_s, 0, RLStep((False,) + (0.0,) * 10, 1.0, 1.0, False, False, 0)),
        ]
        for s_arg, a_arg, step_arg in invalid_observe_calls:
            with self.subTest(action=a_arg, step=step_arg):
                with self.assertRaises(ValueError):
                    agent.observe(s_arg, a_arg, step_arg)  # type: ignore[arg-type]
        self.assertEqual(list(agent.replay), snapshot)


if __name__ == "__main__":
    unittest.main()
