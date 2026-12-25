"""C8 and C9 through mixed resets, action batches and buffer reuse."""

import numpy as np
import pytest
from hypothesis import settings, strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    invariant,
    precondition,
    rule,
    run_state_machine_as_test,
)

from civvis_rl import VecEnv, new_out_buffers

# C5 maps this base to constructor probe 750479 and the first NEXT_STEP
# resets to 759755 and 754743. Later episodes require explicit fixture seeds.
BASE_SEED = 535_278
SEEDS = st.lists(st.integers(750_000, 759_999), min_size=2, max_size=2)
CHOICES = st.lists(st.integers(0, 65535), min_size=2, max_size=2)


class VecEnvMachine(RuleBasedStateMachine):
    def __init__(self):
        super().__init__()
        # Short episodes exercise NEXT_STEP and zero-candidate rows.
        config = {"seats": ["Learner", "Basic", "Basic"], "max_decisions": 3}
        self.env = VecEnv(config, 2, num_threads=2, base_seed=BASE_SEED)
        self.reference = VecEnv(config, 2, num_threads=1, base_seed=BASE_SEED)
        self.out = new_out_buffers(self.env.spec)
        self.held = []
        self.reset([750_001, 750_002])

    def _hold_fresh_arrays(self):
        for key, arr in self.batch.items():
            self.held.append((key, arr, arr.tobytes()))

    @rule(seeds=SEEDS)
    def reset(self, seeds):
        self.batch = self.env.reset(seeds)
        self.reference.reset(seeds)
        self._hold_fresh_arrays()

    def _step(self, choices, out=None):
        actions = [
            choice % int(count) if count else -1
            for choice, count in zip(choices, self.batch["cand_count"], strict=True)
        ]
        expected = self.reference.step(actions)
        self.batch = self.env.step(actions, out=out)
        assert self.batch.keys() == expected.keys()
        for key, arr in self.batch.items():
            if out is not None:
                assert arr is out[key]
            np.testing.assert_array_equal(arr, expected[key], strict=True)
        if out is None:
            self._hold_fresh_arrays()

    def can_step(self):
        # A completed row in episode 1 or later must take the reset rule.
        return ((self.batch["cand_count"] > 0) | (self.batch["episode"] == 0)).all()

    @precondition(can_step)
    @rule(choices=CHOICES)
    def step_valid(self, choices):
        self._step(choices)

    @precondition(can_step)
    @rule(choices=CHOICES)
    def step_out(self, choices):
        self._step(choices, self.out)

    @precondition(lambda self: self.can_step() and self.batch["cand_count"].any())
    @rule(slot=st.integers(0, 1), negative=st.booleans())
    def step_invalid(self, slot, negative):
        counts = self.batch["cand_count"]
        live = np.flatnonzero(counts)
        bad = live[slot % len(live)]
        actions = [0, 0]
        actions[bad] = -1 if negative else int(counts[bad])
        before = self.env.state_hash()
        with pytest.raises(ValueError):
            self.env.step(actions)
        np.testing.assert_array_equal(self.env.state_hash(), before, strict=True)

    @invariant()
    def held_arrays_do_not_change(self):
        for key, arr, original in self.held:
            assert arr.tobytes() == original, key


def test_C8_C9_vec_env_state_machine():
    run_state_machine_as_test(
        VecEnvMachine,
        settings=settings(
            max_examples=32, stateful_step_count=16, derandomize=True, deadline=None
        ),
    )
