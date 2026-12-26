"""Test-only bridge to the same mutation stream as the Rust fog suite."""

import pytest
import torch

from civvis_rl import VecEnv, _core
from civvis_rl.probe_ppo import ProbePolicy


@pytest.mark.test_profiles
@torch.no_grad()
def test_frozen_actor_fog_invariance_1000_pairs():
    visit = getattr(_core, "_visit_fog_pairs", None)
    assert visit is not None, "build the extension with --features test-profiles"
    assert "_visit_fog_pairs" not in _core.__all__
    torch.manual_seed(0)
    policy = ProbePolicy(VecEnv(None, 1, base_seed=535278).spec["cand_vocab_size"]).eval()
    seen = [0, 0]
    detected = [0, 0]

    def logits(sample, *, stock=False):
        if stock:
            # Replace only the stock prefix, retaining the wrapper's extra channels.
            sample["spatial"][:, :sample["stock_spatial"].shape[1]] = sample["stock_spatial"]
            sample["global"][:, :sample["stock_global"].shape[1]] = sample["stock_global"]
        return policy(policy.inputs(sample))[0]

    def compare(met, before, after):
        a, b = logits(before), logits(after)
        assert a.isfinite().any() and torch.equal(a, b)
        seen[met] += 1
        if not torch.equal(logits(before, stock=True), logits(after, stock=True)):
            detected[met] += 1

    assert visit(compare) == 0  # no skipped mutation panics
    assert seen == [1000, 1000]
    print(f"Frozen actor pairs (unmet, met) {seen}, stock divergences {detected}")
    assert min(detected) > 0
