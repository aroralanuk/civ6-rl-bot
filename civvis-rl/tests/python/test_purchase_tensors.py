"""Replay public engineering observations through the stock scorer. No games or training."""

import gzip
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
import torch

from civvis_rl.probe_ppo import ProbePolicy


FIXTURE = Path(__file__).parents[1] / "fixtures" / "av2_buy_rows.jsonl.gz"
SHA256 = "fd7111b81690847c2715f85c78273975babc8e0c91b6d00ae592f41d65cc2b69"
# Pinned V1 vocabulary. Item order below is always Warrior, Scout.
VOCAB_SIZE, ITEM_IDS = 1233, (132, 109)
# In the exact packed order used by support/av2_purchase_alias.rs::tensors.
LAYOUT = np.dtype([
    ("spatial", "<f4", (41, 18, 28)), ("global", "<f4", (48,)),
    ("cand_feats", "<f4", (512, 144)), ("cand_id", "<i4", (512,)),
    ("cand_tiles", "<i4", (512, 4)), ("cand_kind", "<i2", (512,)),
    ("cand_mask", "?", (512,)),
])


def _swap(row, indices):
    swapped = row.copy()
    for key in LAYOUT.names:
        if key.startswith("cand_"):
            swapped[key][indices] = row[key][indices[::-1]]
    return swapped


@pytest.fixture(scope="module")
def openings():
    decoded = gzip.decompress(FIXTURE.read_bytes())
    assert hashlib.sha256(decoded).hexdigest() == SHA256
    cases = [json.loads(line) for line in decoded.splitlines()]
    assert [(r["seed"], r["seat"], r["branch"]) for r in cases] == [
        (seed, seat, b) for seed, seat in [(100123, 0), (100123, 1), (100139, 0)]
        for b in ("blocked", "open")
    ]
    rows = []
    for r in cases:
        data = bytes.fromhex(r["inputs"])
        assert len(data) == LAYOUT.itemsize
        assert hashlib.sha256(data).hexdigest() == r["original"]
        row = np.frombuffer(data, LAYOUT)[0]
        assert [o["unit"] for o in r["orders"]] == ["warrior", "scout"]
        assert r["quotes"] == [80, 60]
        assert row["cand_mask"][r["indices"]].all()
        assert row["cand_id"][r["indices"]].tolist() == [0, 0]
        assert tuple(row["cand_id"][r["production_indices"]]) == ITEM_IDS
        for indices, field in [(r["indices"], "purchase_swap"),
                               (r["production_indices"], "production_swap")]:
            swapped = _swap(row, indices)
            assert hashlib.sha256(swapped.tobytes()).hexdigest() == r[field]
        assert r["original"] == r["purchase_swap"] != r["production_swap"]
        rows.append(row)
    # Allocate separate native-endian, contiguous buffers as in VecEnv. No
    # branch, map, action names, quotes or successful outcomes reach inputs().
    batch = {key: np.stack([r[key] for r in rows]) for key in LAYOUT.names}
    return batch, np.array([r["indices"] for r in cases]).T


@pytest.mark.parametrize("features", [False, True])
@pytest.mark.parametrize("gather", [False, True])
@torch.no_grad()
def test_v1_purchase_pair_has_identical_policy_inputs(openings, features, gather):
    batch, (warrior, scout) = openings
    rows = np.arange(len(warrior))
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(0)
        actor = ProbePolicy(VOCAB_SIZE, cand_feats=features, gather=gather).eval()
    obs = actor.inputs(batch)
    for name in ("ids", "mask", "features"):
        assert torch.equal(obs[name][rows, warrior], obs[name][rows, scout])
    logits, _ = actor(obs)
    assert torch.isfinite(logits[rows, warrior]).all()
    torch.testing.assert_close(logits[rows, warrior], logits[rows, scout], atol=1e-6, rtol=0)


@torch.no_grad()
def test_existing_payload_channel_can_separate_the_pair(openings):
    """Fixed positive control with *only* the two public item IDs supplied."""
    batch, (warrior, scout) = openings
    rows = np.arange(len(warrior))
    with torch.random.fork_rng(devices=[]):
        actor = ProbePolicy(VOCAB_SIZE).eval()
    # Route a single payload component through the existing shared scorer.
    for p in actor.parameters():
        p.zero_()
    actor.payload.weight[ITEM_IDS[0], 0] = 1
    actor.payload.weight[ITEM_IDS[1], 0] = -1
    actor.score[0].weight[0, actor.state[0].out_features] = 1
    actor.score[-1].weight[0, 0] = 1
    for ids, direction in [((0, 0), 0), (ITEM_IDS, 1), (ITEM_IDS[::-1], -1)]:
        payload = batch["cand_id"].copy()
        payload[rows, warrior], payload[rows, scout] = ids
        logits, _ = actor(actor.inputs(dict(batch, cand_id=payload)))
        gap = logits[rows, warrior] - logits[rows, scout]
        assert (gap.sign() == direction).all()
