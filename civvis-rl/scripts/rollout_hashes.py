"""Hash each decision's input tensors and the gameplay state after its action."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path

import numpy as np

from civvis_rl import VecEnv

TENSORS = ("spatial", "global", "cand_feats", "cand_id", "cand_tiles", "cand_kind", "cand_mask")


def rollout(seeds: list[int]) -> list[dict]:
    env = VecEnv(None, len(seeds), profile="domination")
    manifest = env.manifest
    threads = manifest["num_threads"]
    if "RAYON_NUM_THREADS" in os.environ and threads != int(os.environ["RAYON_NUM_THREADS"]):
        raise RuntimeError(f"unexpected Rayon pool size {threads}")
    lo, hi = manifest["seeds"]["train"]
    if not lo <= seeds[0] <= seeds[-1] <= hi:
        raise ValueError("expected a range of training seeds")

    rng = np.random.default_rng(0)
    gameplay = [sha256() for _ in seeds]
    tensors = [sha256() for _ in seeds]
    refusals = np.zeros(len(seeds), dtype=np.int64)
    results = {}
    active = np.arange(len(seeds))
    batch = env.reset(seeds=seeds)
    step = 0
    while active.size:
        # Autoreset ignores index 0. Keep playing the whole batch, recording
        # only the first episode in each slot.
        actions = rng.integers(np.where(batch["terminated"], 1, batch["cand_count"]))
        for i in active:
            for key in TENSORS:
                tensors[i].update(batch[key][i])

        batch = env.step(actions)
        refusals[active] += batch["refused"][active]
        hashes = env.state_hash()
        step += 1
        for i in active:
            gameplay[i].update(hashes[i])
            if batch["terminated"][i]:
                results[seeds[i]] = {
                    "seed": seeds[i],
                    "decisions": step,
                    "refusals": int(refusals[i]),
                    "gameplay_sha256": gameplay[i].hexdigest(),
                    "tensors_sha256": tensors[i].hexdigest(),
                    "final_hash": f"{hashes[i]:016x}",
                    "verdicts": batch["verdict"][i].tolist(),
                }
        active = active[~batch["terminated"][active]]
    return [results[seed] for seed in seeds]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", required=True, metavar="START..STOP", help="exclusive stop")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--check-refusals", action="store_true", help="enforce the 1% rollout limit")
    args = parser.parse_args()
    try:
        start, stop = map(int, args.seeds.split(".."))
    except ValueError:
        parser.error("expected --seeds START..STOP")
    if start >= stop:
        parser.error("seed range must be nonempty")
    rows = rollout(list(range(start, stop)))
    args.out.write_text("".join(json.dumps(row) + "\n" for row in rows))
    if args.check_refusals:
        attempts = sum(row["decisions"] for row in rows)
        refusals = sum(row["refusals"] for row in rows)
        print(f"Refusals {refusals}/{attempts} ({refusals / attempts:.4%})")
        if refusals * 100 > attempts:
            raise SystemExit("Rollout refusal rate exceeds 1%")


if __name__ == "__main__":
    main()
