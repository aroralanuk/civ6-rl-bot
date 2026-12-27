"""Offline paired contrasts of the eight frozen Task 26 enumeration arms.

Usage: python -m scripts.av2.reference_effects --root ARCHIVE
These are retrospective comparisons on assigned development cases. No
screen registration, new games, learner observations or promotion decisions.
"""
import argparse
from collections import Counter
from itertools import product
import json
from pathlib import Path

from . import boundary, causes, interventions, reference
from .causes import require, same

FACTORS = ("view", "supplements", "expansion")
CUBE = tuple(product((0, 1), repeat=3))


def name(bits):
    view, extra, expand = bits
    return ("EF"[view] + "+" * extra + ("-expanded" if expand else "-exact"))


def movement(arm, counters):
    """An expansion request can end without a move or with several steps."""
    requests, steps, arrivals, partial = (
        reference.count(counters, field) for field in
        ("expansion_requests", "expansion_steps", "expansion_arrivals", "partial_expansions"))
    require(arrivals + partial <= min(requests, steps) and (not steps or requests)
            and (not requests or arm.endswith("-expanded")), "inconsistent movement fallback")
    return dict(requests=requests, steps=steps, arrivals=arrivals, partial=partial)


def compare(keys, rows, config):
    """Compare all faces, reorienting the paired reducer at each lower corner."""
    settings = {name(bits): bits for bits in CUBE}
    # Commit only to the assigned rules and case, never to any outcome.
    # This identifies the assignment, not a measured initial board hash.
    roster = [(key, causes.digest([config, causes.compact(key, sort=True).decode()]))
              for key in keys]
    origins = {causes.case(key): origin for key, origin in roster}
    data, states = [], {}
    for key, variant, summary, game, log in rows:
        slot = causes.case(key)
        require(slot in origins and variant in settings and summary is not None
                and all(isinstance(h, str) and h for h in (game, log)), "unpaired outcome")
        data.append((key, origins[slot], settings[variant], summary, None))
        states[slot, variant] = (summary, game, log)

    edges, interactions = {}, {}
    for lower in CUBE[:-1]:
        # Hold the 1 bits fixed. Only the remaining factors can turn on.
        free = [i for i, bit in enumerate(lower) if not bit]
        face = [(k, origin, tuple(bits[i] for i in free), result, missing)
                for k, origin, bits, result, missing in data
                if all(x >= y for x, y in zip(bits, lower))]
        panel = interventions.paired_panel(
            roster, face, factors=[FACTORS[i] for i in free], replicates=1)
        if lower == CUBE[0]:
            assignment = panel["assignment_sha256"]
        start = name(lower)
        for mask, effects in panel["effects"].items():
            changed = [i for i, on in zip(free, mask) if on == "1"]
            if len(changed) > 1:
                label = "+".join(FACTORS[i] for i in changed)
                interactions[f"{label}@{start}"] = effects
                continue
            end = name(tuple(1 if i in changed else bit for i, bit in enumerate(lower)))
            counts = panel["cells"][mask]
            for field, estimate in effects.items():
                for prefix in ("retained", "lost", "gained"):
                    estimate[prefix] = counts[f"{prefix}_{field}"]
                estimate["discordant_maps"] = counts[f"discordant_{field}_maps"]
            for i, field in enumerate(("summary", "game", "log")):
                effects["same_" + field] = sum(same(states[k, start][i], states[k, end][i])
                                               for k in origins)
            edges[f"{start}->{end}"] = effects
    return dict(assignment_sha256=assignment, maps=panel["maps"], cases=len(roster),
                edges=edges, interactions=interactions)


def closed_panel(root):
    folder = root / "reference"
    pairs, first = folder / "pairs.jsonl", folder / "first.jsonl"
    require(causes.sha(pairs) == boundary.PAIRS and causes.sha(first) == boundary.EVENTS,
            "expected the original closed Task 26 projections")
    reference.audit(root)
    rows = {"fog": [], "full": []}
    expansion = {m: {name(bits): Counter() for bits in CUBE} for m in rows}
    native, specs = {}, {}
    for row, events in causes.groups(causes.lines(first), causes.lines(pairs)):
        arm, run, key = row["variant"], row["run_sha256"], row["key"]
        if run not in specs:
            specs[run] = causes.run_spec(folder / run / "run.json", run, arm, boundary.SPLIT)
        before = causes.common(row, events, run, specs[run])
        # E0 is paired with U, not N. It has its own replay and notes checks
        # in reference.audit and is never a corner of the enumerator cube.
        if arm == "E0":
            continue
        require(row["native_detail"]["id"] == "N", "missing native comparator")
        evidence = (row["native"], before)
        require(same(native.setdefault(causes.case(key), evidence), evidence),
                "native endpoint differs between arms")
        after = causes.fields(events[-1])["state"][1]
        mode = causes.mode(key)
        expansion[mode][arm].update(movement(arm, row["ttm_detail"]["counters"]))
        log = f"{after['log_len']}/{after['log']}"
        rows[mode].append((key, arm, row["ttm"], after["game"], log))
    shared = {(s["build_sha256"], causes.digest(s["design"]["config"])) for s in specs.values()}
    require(len(shared) == 1 and len(native) == 200, "mixed releases, rules or keys")
    [(build, config)] = shared
    return dict(schema="av2.reference-effects/1", promotion="HOLD", scope="development",
                pairs_sha256=boundary.PAIRS, first_sha256=boundary.EVENTS,
                build_sha256=build, config_sha256=config,
                modes={m: dict(compare([k for k in causes.keys() if causes.mode(k) == m], group, config),
                               expansion=expansion[m])
                       for m, group in rows.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    print(json.dumps(closed_panel(parser.parse_args().root), sort_keys=True, allow_nan=False))
