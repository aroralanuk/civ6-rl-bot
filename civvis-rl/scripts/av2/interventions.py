"""Task 29 paired diagnostics. Read audited engineering evidence without starting games.

python -m scripts.av2.interventions --engineering --root /path/to/task28/attempt-01
python -m scripts.av2.interventions --compare-engineering PRIOR --root CURRENT
python -m scripts.av2.interventions --historical
python -m scripts.av2.interventions --contrast-plan
python -m scripts.av2.interventions --reconcile ../artifacts/action_v2
python -m scripts.av2.interventions --faith --root /path/to/task27/attempt
python -m scripts.av2.interventions --faith-fixture --root /path/to/task28/attempt
python -m scripts.av2.interventions --faith-continuations --root /path/to/task28/attempt

This diagnostic never promotes an interface. The trace's authoritative hashes are
offline alignment checks only. Matching them does not prove observation equivalence.
"""
import argparse
from collections import Counter
from copy import deepcopy
import csv
from functools import lru_cache
from itertools import islice, product
import json
from pathlib import Path
import re

import numpy as np

from scripts import ttm_stats
from . import baseline, causes, custody, execution, faith, gates, trajectories, turn_receipts
from .causes import require, same, uint

LEGACY = "M-L-0-legacy"
VARIANTS = ({LEGACY} | {f"M-{m}-{n}-checkpoint" for m in "RV" for n in range(3)}
            | {f"M-{m}-2-fresh" for m in "RV"})
SEEDS = (100123, 100139)
CONTRASTS = Path(__file__).with_name("contrasts.json")
INVENTORY = causes.ROOT / "results/action_v2/families-992b59c6b868/coverage.csv"
VERDICTS = ("military_capital_win", "military_capital_loss", "draw_turn_cap",
            "unfounded_capital_end", "peaceful_transfer_end", "policy_stall", "opponent_stall")


def contrast_plan(design=None):
    """Section 5.3 step 1. Expand candidate lab controls without allocating a map.

    U keeps the rest of the proposed turn after a skip. M uses the legacy
    menu. F uses stock observed enumeration with movement expansion. Null K
    and cap are diagnostic unsliced and uncapped settings. Removing the C10
    mask here never changes refusal semantics or authorizes a learner arm.
    """
    d = causes.read(CONTRASTS) if design is None else design
    require(set(d) == {"schema", "civvis", "inventory_sha256", "study", "panels",
                       "remove", "menus", "levels", "planners"}
            and d["schema"] == "task29.controls/1" and d["study"] == "screen1"
            and d["civvis"] == causes.PIN and d["inventory_sha256"] == causes.sha(INVENTORY),
            "unreviewed scope or action inventory")
    require(same(d["panels"], [dict(opp="Basic", max_turns=250, replicates=1),
                               dict(opp="Random", max_turns=100, replicates=2)]),
            "not the complete screen1 design")
    with INVENTORY.open(newline="") as f:
        rows = list(csv.DictReader(f))
    groups = {}
    for row in rows:
        groups.setdefault(row["group"], []).append(row["tag"])
    require(len(rows) == len({r["tag"] for r in rows}) == 88
            and len(d["remove"]) == len(set(d["remove"])) == 9
            and set(d["remove"]) == groups.keys() - {"end", "mandatory", "fixed_tactical", "Mv"}
            and set(groups["Mv"]) == {"move", "move_to"}, "missing or protected action group")
    menus, levels, planners = d["menus"], d["levels"], d["planners"]
    require(set(menus) == {"F", "M"} and same(planners, dict(checkpoint=[0,1,2], fresh=[0,2]))
            and same(levels, dict(automation=[False,True], auto_single=[False,True], mask_refused=[True,False],
                                  cap=[64,128,None], k=[512,1024,None])), "missing or duplicated contrast")
    variants, edges = {}, []

    def compare_to(control, name, field):
        before, after = variants[control], variants[name]
        require({k for k in before.keys() | after.keys() if not same(before[k], after[k])} == {field},
                "confounded intervention")
        edges.append(dict(control=control, variant=name, factor=field))

    def change(control, name, field, value):
        require(name not in variants, "duplicate intervention")
        variants[name] = {**variants[control], field: value}
        compare_to(control, name, field)

    variants["U"] = dict(profile="U", retain_tail=True, skip=[], move_to="native",
                         membership="unrestricted", queue=False)
    for group in d["remove"]:
        change("U", "U-without-"+group, "skip", sorted(groups[group]))
    # Preserve the archived two-kind purchase deletion separately from P.
    for label, tags in [("unit-building", ["buy","buy_building"]), ("district", ["buy_district"]),
                        ("government", ["government"]), ("cards", ["slot_policy","unslot_policy"])]:
        change("U", "U-without-"+label, "skip", tags)
    change("U", "U-no-endpoints", "move_to", "offered_steps")
    # Item ignores only the site. Exact adds location. Queue independently
    # masks same-front and second changes, exactly as in the archival control.
    change("U", "U-item", "membership", "item")
    change("U-item", "U-site", "membership", "exact")
    compare_to("U", "U-site", "membership")
    change("U", "U-queue", "queue", True)
    change("U-site", "U-exact-queue", "queue", True)
    compare_to("U-queue", "U-exact-queue", "membership")
    change("U-exact-queue", "U-substitute", "membership", "first_offered_same_item")

    for profile in ("F", "M"):
        legacy = profile == "M"
        base = menus[profile]
        require(same(base, dict(automation=legacy, auto_single=legacy, mask_refused=True,
                                k=512 if legacy else None, cap=64 if legacy else None)), "changed control")
        variants[profile] = dict(base, profile=profile, mode="L", extra=0, fresh_per_turn=False)
        for factor, values in levels.items():
            for value in values:
                if not same(value, base[factor]):
                    change(profile, f"{profile}-{factor}-{json.dumps(value)}", factor, value)
        for mode in ("R", "V"):
            checkpoint = f"{profile}-{mode}-0-checkpoint"
            change(profile, checkpoint, "mode", mode)
            for memory, budgets in planners.items():
                zero = f"{profile}-{mode}-0-{memory}"
                if memory == "fresh":
                    change(checkpoint, zero, "fresh_per_turn", True)
                for extra in budgets[1:]:
                    name = f"{profile}-{mode}-{extra}-{memory}"
                    change(zero, name, "extra", extra)
                    if memory == "fresh":
                        compare_to(f"{profile}-{mode}-{extra}-checkpoint", name, "fresh_per_turn")
        for memory, budgets in planners.items():
            for extra in budgets:
                compare_to(f"{profile}-R-{extra}-{memory}", f"{profile}-V-{extra}-{memory}", "mode")

    require(len({causes.compact(v, sort=True) for v in variants.values()}) == len(variants), "duplicate treatment")
    pairs = 12 * 2 * sum(p["replicates"] for p in d["panels"])
    plan = dict(schema=d["schema"], study=d["study"], civvis=d["civvis"], inventory_sha256=d["inventory_sha256"],
                maps=12, seats=[0,1], fog_honest=True, panels=d["panels"], pairs_per_variant=pairs,
                outcomes=pairs * len(variants), variants=variants, edges=edges, promotion="HOLD")
    return dict(plan, design_sha256=baseline.digest(causes.compact(plan, sort=True)))


def effects(origins, rows):
    """Paired differences at the all-off corner for a preregistered 2×2×2.

    Each row is (case, pre-treatment identity, three binary switches, win).
    A documented unreachable cell has win=None and propagates to each affected
    contrast. A missing cell is an error. Return vectors in assignment order,
    preserving seats, replicates and maps for subsequent clustered inference.
    """
    require(origins and all(origins.values()), "missing pre-treatment roster")
    cells = {}
    for key, origin, bits, win in rows:
        require(key in origins and same(origins[key], origin), "unmatched trial origin")
        bits = tuple(bits)
        require(len(bits) == 3 and all(uint(x) and x <= 1 for x in bits), "invalid factors")
        require(win is None or uint(win) and win <= 1, "invalid win")
        require((key, bits) not in cells, "duplicate trial cell")
        cells[key, bits] = win
    require(len(cells) == len(origins) * 8, "incomplete trial assignment")
    return _differences(origins, cells, 3)


def _differences(origins, cells, width):
    result = {}
    for mask in product((0, 1), repeat=width):
        if not any(mask):
            continue
        # Inclusion-exclusion on the face with all other switches fixed off.
        face = list(product(*(range(bit + 1) for bit in mask)))
        values = []
        for key in origins:
            if any(cells[key, bits] is None for bits in face):
                values.append(None)
            else:
                values.append(sum((-1) ** (sum(mask) - sum(bits)) * cells[key, bits] for bits in face))
        result["".join(map(str, mask))] = values
    return result


def _panel_key(key):
    require(set(key) == gates.CASE_FIELDS and all(uint(key[k]) for k in
            ("seed","seat","replicate","opponent_seed_salt","max_turns"))
            and key["seat"] < 2 and key["max_turns"] > 0 and type(key["fog_honest"]) is bool
            and isinstance(key["study"], str) and key["study"]
            and key["opp"] in ("Basic","Random") and key["free_cities"] == "Basic", "invalid panel key")
    return key["seed"], key["seat"], key["replicate"]


def _interval(values, maps, width):
    # Never condition an effect on the subset where all treatments happened
    # to be possible. Keep that missingness visible at the original map.
    clusters = [values[i*width:(i+1)*width] for i in range(len(maps))]
    sums = [sum(row) if None not in row else None for row in clusters]
    if None in sums:
        return dict(delta=None, ci95=None, map_sums=sums)
    point, lo, hi = ttm_stats.interval(np.asarray(clusters, dtype=np.int64))
    return dict(delta=float(point), ci95=[float(lo),float(hi)], map_sums=sums)


def paired_panel(roster, rows, *, factors, replicates):
    """Describe one fully assigned development panel. No acceptance decision.

    Roster entries are (CaseKey, pre-treatment digest) fixed independently
    of outcomes. Rows are (CaseKey, same digest, binary settings, teacher-first
    summary, unreachable reason). Supply exactly one of summary or reason.
    Callers must verify the digest's inputs and custody before using this
    reader. Interactions use the all-off background. Rates are fractions.
    """
    require(1 <= len(factors) <= 3 and all(isinstance(x,str) and x.strip() for x in factors)
            and len(factors) == len(set(factors)) and uint(replicates) and replicates > 0, "invalid design")
    assigned, settings, rng = {}, set(), set()
    for key, origin in roster:
        slot = _panel_key(key)
        require(slot not in assigned and isinstance(origin, str) and re.fullmatch("[a-f0-9]{64}",origin),
                "duplicate case or missing origin")
        assigned[slot] = key.copy(), origin
        settings.add((key["study"],key["opp"],key["max_turns"],key["fog_honest"]))
        if key["opp"] == "Random":
            word = key["seed"] ^ key["opponent_seed_salt"] ^ (1-key["seat"])
            require(word not in rng, "reused RandomAI stream")
            rng.add(word)
    maps = sorted({k[0] for k in assigned})
    require(len(settings) == 1 and maps and len(assigned) == len(maps)*2*replicates,
            "mixed or unbalanced panel")
    ordered = list(product(maps, range(2), range(replicates)))
    require(set(ordered) == assigned.keys(), "missing seat or replicate")
    cells, missing = {}, {}
    for key, origin, bits, summary, reason in rows:
        slot, bits = _panel_key(key), tuple(bits)
        require(slot in assigned and same(assigned[slot], (key, origin)) and len(bits) == len(factors)
                and all(uint(bit) and bit < 2 for bit in bits) and (slot,bits) not in cells,
                "unmatched assignment, origin or setting")
        if summary is None:
            require(isinstance(reason,str) and reason.strip(), "undocumented unreachable treatment")
            missing[slot,bits] = dict(key=assigned[slot][0], bits=bits, reason=reason)
        else:
            require(reason is None, "conflicting treatment result")
            gates._validate_arm(summary, key["seat"], key["max_turns"], "intervention")
        # Extract the two scalars before a streaming producer can reuse its buffer.
        cells[slot,bits] = None if summary is None else dict(
            winner=summary["winner"], verdict=summary["verdict"])
    cube = list(product((0,1), repeat=len(factors)))
    require(len(cells) == len(assigned)*len(cube), "incomplete trial grid")
    summary, effects_by_mask = {}, {}
    for bits in cube:
        verdicts, winners = Counter(), Counter()
        for k in ordered:
            value = cells[k,bits]
            if value is not None:
                verdicts[VERDICTS[value["verdict"]]] += 1
                winner = value["winner"]
                winners["none" if winner is None else "teacher" if winner == k[1] else "opponent"] += 1
        observed = sum(verdicts.values())
        summary[bits] = dict(unreachable=len(ordered)-observed, observed=observed,
                             draws=verdicts["draw_turn_cap"],
                             military_losses=verdicts["military_capital_loss"],
                             verdicts={v:verdicts[v] for v in VERDICTS},
                             winners={w:winners[w] for w in ("teacher","opponent","none")})
    for endpoint in ("civvis", "military"):
        wins = {(k,bits): None if v is None else int(
            v["winner"] == k[1] if endpoint == "civvis" else v["verdict"] == 0)
            for (k,bits), v in cells.items()}
        for bits in cube:
            pairs = [(k[0],wins[k,cube[0]],wins[k,bits]) for k in ordered]
            joined = [(seed,x,y) for seed,x,y in pairs if x is not None and y is not None]
            record = summary[bits]
            record[endpoint+"_wins"] = sum(wins[k,bits] == 1 for k in ordered)
            record["comparable"] = len(joined)
            for name, pattern in (("retained",(1,1)), ("lost",(1,0)), ("gained",(0,1))):
                record[name+"_"+endpoint] = sum((x,y) == pattern for _,x,y in joined)
            record["discordant_"+endpoint+"_maps"] = len({s for s,x,y in joined if x != y})
        for mask, vector in _differences(ordered, wins, len(factors)).items():
            effects_by_mask.setdefault(mask,{})[endpoint] = _interval(vector, maps, 2*replicates)
    return dict(scope="diagnostic", promotion="HOLD", maps=maps, pairs=len(ordered),
                assignment_sha256=causes.digest([causes.compact(assigned[k],sort=True).decode() for k in ordered]),
                factors=list(factors), replicates=replicates, effects=effects_by_mask,
                cells={"".join(map(str,k)):v for k,v in summary.items()},
                unreachable=[missing[k] for k in sorted(missing)])


def screen_keys(seeds):
    """Project the Rust screen1 CaseKeys. This is not a map authorization."""
    plan = contrast_plan()
    seeds = list(seeds)
    require(len(seeds) == plan["maps"] and all(uint(k) and k in range(*custody.POLICY["screen"]) for k in seeds)
            and len(set(seeds)) == len(seeds), "wrong screen1 panel")
    for panel in plan["panels"]:
        for seed, seat, rep in product(sorted(seeds), plan["seats"], range(panel["replicates"])):
            salt = custody.random_salt(plan["study"],seed,seat,rep) if panel["opp"] == "Random" else 0
            yield dict(study=plan["study"], seed=seed, seat=seat, fog_honest=True, replicate=rep,
                       opponent_seed_salt=salt, opp=panel["opp"], free_cities="Basic", max_turns=panel["max_turns"])


def screen_manifests(seeds, manifests, *, build_sha256, protocol_sha256, split_sha256, inputs_sha256, workers):
    """Check all run bytes against the registered grid and the caller's commitments."""
    seeds = sorted(seeds)
    plan = contrast_plan()
    pinned, _ = causes.read(causes.ROOT / "tools/ttm/tests/fixtures/av2_screen1_designs.json")
    require(uint(workers) and workers > 0 and isinstance(inputs_sha256, dict)
            and all(isinstance(k,str) and k for k in inputs_sha256)
            and all(isinstance(h,str) and re.fullmatch("[0-9a-f]{64}",h)
                    for h in (protocol_sha256, split_sha256, build_sha256, *inputs_sha256.values())),
            "invalid screen1 commitments")
    runs = {panel["opp"]:{} for panel in plan["panels"]}
    identities = []
    for run, data in manifests:
        spec = causes.decode(data)
        require(isinstance(spec,dict) and causes.digest(spec)==run, "invalid screen1 run digest")
        build, d = spec.get("build"), spec.get("design")
        require(isinstance(build,dict) and causes.digest(build)==build_sha256
                and build["clean"] is True and build["submodule_clean"] is True
                and build["features"]==causes.FEATURES and build["civvis_commit"]==causes.PIN
                and build["profile"]=="release", "unreviewed screen1 build")
        require(isinstance(d,dict) and isinstance(d.get("config"),dict)
                and isinstance(d["config"].get("seats"),list) and len(d["config"]["seats"])==3
                and isinstance(d["config"]["seats"][1],str) and isinstance(d.get("variant"),str)
                and isinstance(d.get("executor"),str) and isinstance(d.get("settings"),dict),
                "invalid screen1 design")
        # Reproduce RunSpec's compact serialization, including the order of the
        # fields. The draft digest is shared by all runs and cannot identify one.
        identity = causes.digest(d)
        expected = dict(schema="av2.run/1", build=build, build_sha256=build_sha256,
                        executor_sha256=causes.digest([build["repo_commit"],d["executor"],d["settings"]]),
                        command="interventions", workers=workers, protocol_sha256=protocol_sha256,
                        split_sha256=split_sha256, inputs_sha256=dict(sorted(inputs_sha256.items())),
                        design=d, design_sha256=identity, seeds=seeds,
                        seed_plan_sha256=causes.digest([seeds,"screen1",[True],d["config"]]))
        require(data == causes.compact(expected), "changed screen1 run or provenance")
        opp, name = d["config"]["seats"][1], d["variant"]
        require(opp in runs and name in plan["variants"] and name not in runs[opp]
                and d["settings"].get("contrast_sha256")==plan["design_sha256"]
                and same(d["settings"].get("treatment"), plan["variants"][name]), "wrong screen1 design")
        runs[opp][name] = run
        identities.append(identity)
    require(causes.digest(sorted(identities))==pinned, "incomplete or changed Rust design grid")

    return runs


def verified_screen_panel(seeds, assignments, observations, manifests, *, build_sha256,
                          protocol_sha256, split_sha256, inputs_sha256, workers):
    """Bind closed, audited shards to the exact 112 Rust runs before reduction.

    Pass (directory digest, run.json bytes) and (directory digest, initial digest,
    row) streams. The caller supplies independent custody, protocol, build and
    input commitments and has already checked the constructor and event logs.
    This reader neither authorizes a run nor certifies timing or capability.
    """
    seeds = sorted(seeds)
    plan = contrast_plan()
    runs = screen_manifests(seeds, manifests, build_sha256=build_sha256,
                            protocol_sha256=protocol_sha256, split_sha256=split_sha256,
                            inputs_sha256=inputs_sha256, workers=workers)

    def joined():
        for directory, origin, row in observations:
            name = row["variant"]
            run = runs.get(row["key"]["opp"],{}).get(name)
            require(run is not None and run==directory==row.get("run_sha256"), "wrong screen1 run identity")
            yield plan["design_sha256"],plan["variants"][name],origin,row

    return dict(screen_panel(seeds, assignments, joined()), runs=runs)


def screen_panel(seeds, assignments, observations):
    """Section 5.3 step 1, for audited whole games only. No selection or grading.

    The producer supplies independently fixed (key, initial digest, N summary)
    assignments and (plan digest, variant settings, initial digest, OutcomeRow)
    observations. The caller verifies custody, build, witnesses and run manifests
    before this reduction. Even a never-triggered switch owes a full outcome.
    Unreachable shared-prefix experiments use paired_panel separately.
    """
    plan = contrast_plan()
    variants = plan["variants"]

    def slot(key):
        return (key["opp"], *_panel_key(key))

    expected = {slot(k):k for k in screen_keys(seeds)}
    assigned, cases, native_paths = {}, {}, {}
    for key, origin, native in assignments:
        i = slot(key)
        require(i not in assigned and same(expected.get(i),key) and isinstance(origin,str)
                and re.fullmatch("[a-f0-9]{64}",origin), "misaligned screen1 control")
        gates._validate_arm(native,key["seat"],key["max_turns"],"screen1 N")
        assigned[i] = origin, deepcopy(native)
    require(assigned.keys() == expected.keys(), "missing screen1 control")
    for design, settings, origin, row in observations:
        # Detach nested cost and snapshot buffers before advancing the iterator.
        row = deepcopy(row)
        key, name = row["key"], row["variant"]
        i = slot(key)
        require(row["schema"] == "av2.outcome/1" and same(expected.get(i),key)
                and design == plan["design_sha256"] and name in variants and (i,name) not in cases
                and same(variants[name],settings) and row["executor"] == settings.get("mode","U"),
                "unmatched screen1 treatment")
        require(assigned[i][0] == origin and same(row["native"],assigned[i][1]), "unpaired game or native")
        native = row.get("native_detail")
        require(isinstance(native, dict) and native.get("id") == "N"
                and isinstance(row.get("ttm_detail"), dict) and row["ttm_detail"].get("id") == row["executor"],
                "wrong screen1 arm evidence")
        # N is rerun for every treatment. Its intermediate economy and capital
        # transfers must also match when its terminal summary happens to agree.
        path = {k:v for k,v in native.items() if k not in ("cpu_ns", "wall_ns")}
        require(same(native_paths.setdefault(i,path),path), "native path changed between treatments")
        require(row["ttm"] is not None, "missing whole-game outcome")
        gates._validate_arm(row["ttm"],key["seat"],key["max_turns"],"screen1 treatment")
        require(uint(row["coverage"]["decisions"]) and all(uint(row["ttm_detail"][field])
                for field in ("cpu_ns","caps","overflows","replans")), "invalid screen1 cost")
        cases[i,name] = row
    require(len(cases) == plan["outcomes"], "incomplete screen1 outcomes")

    def analyse(panel):
        opp = panel["opp"]
        ids = [i for i in expected if i[0] == opp]
        roster = [(expected[i],assigned[i][0]) for i in ids]

        def compare(names, factors):
            def rows():
                for i in ids:
                    for j, name in enumerate(names):
                        bits = tuple(map(int,format(j, f"0{len(factors)}b")))
                        arm = assigned[i][1] if name == "N" else cases[i,name]["ttm"]
                        yield expected[i], assigned[i][0], bits, arm, None
            return paired_panel(roster, rows(), factors=factors, replicates=panel["replicates"])

        def contrast(control, variant, factor):
            p = compare((control,variant),(factor,))
            return dict(control=control, variant=variant, factor=factor,
                        paired=p["cells"]["1"], effects=p["effects"]["1"])

        results = {}
        for name in variants:
            rows = [cases[i,name] for i in ids]
            costs = Counter()
            for r in rows:
                costs.update({k:r["ttm_detail"][k] for k in ("cpu_ns","caps","overflows","replans")})
                costs["decisions"] += r["coverage"]["decisions"]
            if any(r["ttm_detail"]["cpu_ns"] == 0 for r in rows):
                costs["cpu_ns"] = None  # The lab uses zero when CPU was unmeasured.
            execution_costs = execution.summarize(rows, variants[name])
            trajectory = trajectories.paired(rows)
            results[name] = {**contrast("N",name,"interface"), **costs,
                             "execution":execution_costs, "trajectory":trajectory}
        production = compare(("U","U-queue","U-site","U-exact-queue"),("exact_membership","queue_rules"))
        return dict(pairs=len(ids), unrestricted=execution.unrestricted(cases[i,"U"] for i in ids),
                    variants=results, edges=[contrast(**e) for e in plan["edges"]],
                    production=production, native=compare(("N","U"),("interface",))["cells"]["0"])

    return dict(schema="task29.screen1/1", design_sha256=plan["design_sha256"], promotion="HOLD",
                outcomes=len(cases), panels={p["opp"]:analyse(p) for p in plan["panels"]})


def historical():
    """Frozen C pairs are descriptive controls. Their backgrounds differ."""
    manifest, frozen = causes.history()
    source = manifest["controls"]["comparison"]["historical_sha256"]
    outputs = {}
    for mode in ("fog","full"):
        roster, rows = [], []
        for key in causes.keys():
            if causes.mode(key) != mode:
                continue
            origin = causes.digest([causes.PIN, "C", key])
            roster.append((key,origin))
            pair = frozen[causes.case(key)]
            for bit, name in enumerate(("native","ttm")):
                rows.append((key,origin,(bit,),pair[name],None))
        outputs[mode] = paired_panel(roster,rows,factors=("native_to_legacy",),replicates=1)
    return dict(schema="task29.historical/1", source_sha256=source, pin=causes.PIN,
                scope="frozen C, descriptive", promotion="HOLD", modes=outputs)


def control_case(key, pair, replay, menu, control, terminal):
    """Match the observed U endpoints, not the later all-seat reconstruction."""
    def hashes(row):
        raw = row["hashes"]
        require(all(uint(raw[k]) and raw[k] < 2**64 for k in ("gameplay","log")), "invalid terminal hash")
        return {name: f"fnv1a64:{raw[field]:016x}" for field, name in (("gameplay","game"), ("log","log"))}

    require(same(key, control["key"]) and same(replay["ttm"], pair["native"])
            and same(control["native"], pair["native"]) and same(control["ttm"], pair["native"])
            and same(menu["ttm"], pair["ttm"]) and same(menu["coverage"], pair["coverage"]),
            f"unmatched native, U or M results for {key}")
    counts = control["ttm_detail"]["counters"]
    require(all(same(replay[k],0) for k in ("skipped","refused","substitutions"))
            and uint(replay["orders"]) and same(counts["replay_requested"], replay["orders"])
            and same(counts["replay_applied"], replay["orders"])
            and same([counts["replay_skips"],counts["replay_refusals"]],[0,0])
            and all(terminal[k] == v for k,v in hashes(replay).items()), f"U replay drift for {key}")
    # Task 24's missing() checks ended-turn and past-K before actor ownership.
    # An absent ID and an ID owned by another player share the same historical bin.
    requested, covered = (menu["coverage"][k] for k in ("requested","covered"))
    require(covered.keys() <= requested.keys() and all(uint(n) for d in (requested, covered) for n in d.values()),
            "invalid historical coverage")
    missing = Counter(requested)
    missing.subtract(covered)
    reasons = Counter()
    melee = dict(requested=requested.get("attack",0), covered=covered.get("attack",0),
                 missed=missing["attack"], unit_missing=0, no_moves=0, other=0)
    for label, n in menu["diagnostic"]["why"].items():
        kind, cause = label.split(":")
        require(uint(n) and n > 0 and kind in requested, "invalid miss count")
        reasons[kind] += n
        if kind == "attack":
            require(cause in ("unit_missing","no_moves","other","ended","past_k","refused"),
                    "unknown historical attack classification")
            melee[cause] = n
    require(missing == reasons, f"unbalanced miss counts for {key}")
    return dict(seed=key["seed"], seat=key["seat"], orders=replay["orders"],
                melee=melee, U=hashes(replay), M=hashes(menu))


def reconcile(assets):
    """Read the immutable Task 24 and 25 results. No constructor or ledger writes."""
    manifest, frozen = causes.history()
    reproduced = causes.read(causes.ROOT / "results/action_v2/reproduce-2e0f66d00ae4/manifest.json")
    base = assets / reproduced["run_sha256"] / "baseline"
    controls = assets / manifest["run_sha256"]
    spec = reproduced["original_spec_fields"]
    run = causes.ROOT / "results/action_v2/controls-34e139886c4f/run.json"
    inputs = {}
    require(spec["base"]["head"] == causes.BASE and spec["base"]["pin"] == causes.PIN
            and causes.sha(base / "build.json") == reproduced["original_build_json_sha256"]
            and causes.sha(run) == manifest["run_sha256"]
            and causes.read(run)["build"]["rules_fingerprint"] == spec["rules_fingerprint"]
            and spec["history_sha256"] == baseline.HISTORY_SHA == manifest["controls"]["comparison"]["historical_sha256"],
            "archive source mismatch")
    for name in ("cases.jsonl","ttm_basic_t250.jsonl","src/baseline_menu.rs","src/baseline_factors.rs",
                 "src/baseline_control.rs"):
        source = reproduced["outputs_sha256"] if "/" not in name else spec["source_sha256"]
        inputs[name] = causes.sha(base / name)
        require(inputs[name] == source[Path(name).name], f"changed baseline input {name}")
    faith.check_archive(base / "turn137.jsonl")
    endpoints = causes.controls(controls, inputs, manifest, frozen)
    pairs = baseline.index_pairs(list(causes.lines(base / "ttm_basic_t250.jsonl")))
    cases = baseline.index_cases(causes.lines(base / "cases.jsonl"))
    for key in causes.keys():
        pair = pairs[key["seed"],key["seat"],key["fog_honest"]]
        require(pair["build"] == spec["cli_build"], "wrong reproduction build")
        causes.frozen_pair(pair, frozen[causes.case(key)])
    matched, roster, production, total = [], [], [], Counter()
    # SitesOnly checks exact typed membership, including every non-site item.
    # MenuProduction is the joint gate. Neither this nor QueueOnly substitutes.
    cells = {"00":"control", "10":"sites_only", "01":"queue_only", "11":"menu_production"}
    rows = list(causes.lines(controls / "controls/pairs.jsonl"))
    replay = execution.unrestricted(rows)
    require(not replay["discrepancies"], f"historical N/U drift: {replay['discrepancies'][:1]}")
    for key, row in zip(causes.keys(fog_only=True), rows, strict=True):
        seed, seat = key["seed"], key["seat"]
        arms = {name:cases[name,seed,seat] for name in baseline.ARMS}
        expected = dict(key, salt=key["opponent_seed_salt"], run_sha256=reproduced["run_sha256"])
        del expected["opponent_seed_salt"]
        for name, arm in arms.items():
            require(all(same(arm[k],v) for k,v in expected.items())
                    and (name == "native" or arm["rules_fingerprint"] == spec["rules_fingerprint"]),
                    f"unpaired {name} for {key}")
        pair = pairs[seed,seat,True]
        require(same(arms["native"]["ttm"], pair["native"]), "different original control")
        item = control_case(key, pair, arms["control"], arms["trace"], row, endpoints[causes.case(key)]["U"])
        matched.append(item)
        total.update(item["melee"])
        origin = causes.digest([causes.BASE, causes.PIN, spec["rules_fingerprint"], key])
        roster.append((key,origin))
        for bits, name in cells.items():
            require(same(arms[name]["substitutions"],0), "substitution in exact-membership control")
            production.append((key,origin,tuple(map(int,bits)),arms[name]["ttm"],None))
    panel = paired_panel(roster, production, factors=("exact_membership","queue_rules"), replicates=1)
    # Reproduce the original hash-bound task29.reconciliation/1 projection.
    # New diagnostic reports retain both complete partitions.
    for cell in panel["cells"].values():
        del cell["verdicts"], cell["winners"]
    return dict(schema="task29.reconciliation/1", scope="historical C", promotion="HOLD",
                base=causes.BASE, pin=causes.PIN, task24=reproduced["run_sha256"], task25=manifest["run_sha256"],
                history_sha256=baseline.HISTORY_SHA, inputs=inputs, matched_pairs=len(pairs), fog=matched,
                replayed_orders=sum(r["orders"] for r in matched), melee=total,
                production_conditions=cells, production=panel)


@lru_cache(maxsize=36)
def _comparison_limit(variant, executor):
    """Only the fixed F/M design can change the evidence reader's width."""
    settings = contrast_plan()["variants"].get(variant)
    require(settings and settings["profile"] in ("F", "M") and settings["mode"] == executor,
            "wrong comparison variant or executor")
    return settings["k"]


def menu(event):
    """Read the exact ordered K-limited pre-step prefix, never the post-state."""
    entries = [r for r in event["resources"] if r["field"] == "offered_prefix"]
    i = event["index"]
    if i is None:
        require(not entries, "unexpected offer on a non-choice")
        return None
    require(len(entries) == 1 and entries[0]["after"] is None, "missing or duplicate offered prefix")
    actions = entries[0]["before"]
    limit = 512
    if event.get("key", {}).get("study") == "screen1":
        limit = _comparison_limit(event.get("comparison_variant"), event["arm"])
    require(isinstance(actions, list) and uint(i) and uint(event["prefix_len"])
            and i < len(actions) == event["prefix_len"] and (limit is None or len(actions) <= limit)
            and all(isinstance(a, dict) and isinstance(a.get("type"), str) for a in actions)
            and same(actions[i], event["action"]), "incorrect index or stale menu")
    return actions


def _relations(actual, control):
    """One pass. After a break, a later matching state never restores the prefix."""
    blocked = None
    for i, a in enumerate(actual):
        if i >= len(control):
            yield dict(relation="unmatched", reason="control_ended")
            continue
        if blocked is not None:
            yield blocked.copy()
            continue
        b = control[i]
        if (not all(same(a[k], b[k]) for k in ("decision","turn","before"))
                or not same(a.get("automatic_before", []), b.get("automatic_before", []))):
            blocked = dict(relation="unmatched", reason="state", first=i)
            yield blocked.copy()
            continue
        left, right = menu(a), menu(b)
        equal = same(left, right)
        relation = "same_choice" if a["index"] == b["index"] else "different_choice"
        if not equal:
            relation = "different_menu"
        after = same(a["after"], b["after"])
        if relation != "same_choice" or not after or not same(a["refused"], b["refused"]):
            blocked = dict(relation="unmatched", reason="earlier_transition", first=i)
        yield dict(relation=relation, offered_by_control=equal or any(same(a["action"], r) for r in right),
                   action=b["action"], index=b["index"], source=b["source"], menu=right,
                   refused=b["refused"], same_after=after)


def compare(actual, control, i):
    """Compare at the same choice offset only if the full prior prefix agrees."""
    require(uint(i) and i < len(actual), "bad decision offset")
    return next(islice(_relations(actual,control), i, None))


def proposal(reports, turn, plan):
    return [d for d in reports[turn]["ledger"] if d["plan"] == plan and d["status"] != "synthetic"]


def first_split(left, right):
    """Inspect the whole continuation. A replan can agree for several choices first."""
    a, b = left[0], right[0]

    def witness(side, i):
        if i >= len(side[0]):
            return None
        e = side[0][i]
        return dict(turn=e["turn"], before=e["before"], plan=e["plan"], index=e["index"],
                    source=e["source"], action=e["action"], refused=e["refused"], menu=menu(e),
                    proposal=proposal(side[1], e["turn"], e["plan"]))

    aligned = _relations(a, b)
    for i in range(max(len(a), len(b))):
        if i >= min(len(a), len(b)):
            relation = "unmatched"
        else:
            pair = next(aligned)
            relation = pair["relation"]
            if relation == "same_choice":
                if pair["same_after"] and a[i]["refused"] == b[i]["refused"]:
                    continue
                relation = "different_result"
        return dict(relation=relation, decision=i, left=witness(left, i), right=witness(right, i))
    return dict(relation="matched_choices", decisions=len(a))


def frames(case, controls):
    """One record per additional proposal, including empty and fallback-only frames."""
    decisions, reports = case
    # Index the first attempted choice of each additional proposal. The
    # witnesses below need no other decisions once a prefix has been checked.
    first = {}
    for e in decisions:
        if e["plan"] > 1:
            first.setdefault((e["turn"],e["plan"]),e)
    needed = {e["decision"] for e in first.values()}
    stop = max(needed,default=-1) + 1
    matches = {name:{i:r for i,r in enumerate(islice(_relations(decisions,other),stop)) if i in needed}
               for name,(other,_) in controls.items()}
    results = []
    for turn, report in reports.items():
        recovered = 0
        for plan in range(2, report["plans"] + 1):
            orders = proposal(reports, turn, plan)
            success = any(d["status"] in ("exact", "arrival") for d in orders)
            recovered += success
            item = dict(turn=turn, plan=plan, recovered=success, proposal=orders,
                        initial=proposal(reports, turn, 1), selection=None)
            results.append(item)
            selection = first.get((turn,plan))
            if selection is None:
                require(not success, "recovered proposal without an attempt")
                for name in controls:
                    item[name] = {"relation": "no_selection"}
                continue
            i = selection["decision"]
            item["selection"] = dict(action=selection["action"], index=selection["index"],
                                     menu=menu(selection), source=selection["source"], decision=i,
                                     refused=selection["refused"], before=selection["before"])
            for name, (other, other_reports) in controls.items():
                comparison = matches[name][i]
                if comparison["relation"] != "unmatched":
                    comparison["proposal"] = proposal(other_reports, turn, other[i]["plan"])
                item[name] = comparison
        require(uint(report["recovered"]) and recovered == report["recovered"], "incorrect recovery total")
    return results


def fingerprint(cases):
    """Match the Task 28 coordinator's timing-independent audit commitment."""
    omit = {"planning_ns", "replan_ns", "wall_ns", "cpu_ns", "run_sha256"}

    def normalized(value):
        if isinstance(value, dict):
            return {k: normalized(v) for k, v in value.items() if k not in omit}
        if isinstance(value, list):
            return list(map(normalized, value))
        return value

    return baseline.digest(baseline.encode(normalized(cases)))


def verify_design(d):
    require(d["settings"].get("executor_diagnostics") == 3, "need ordered-menu diagnostics")
    require(d["study"] == "engineering" and d["variant"] in VARIANTS
            and d["arms"] == ["N", d["executor"]] and d["executor"] == d["variant"][2]
            and d["config"]["k_max"] == 512 and d["config"]["max_turns"] == 3,
            "unexpected executor design")
    _, mode, budget, memory = d["variant"].split("-")
    expected = dict(mode=mode, extra=int(budget), fresh_per_turn=memory == "fresh")
    require(same(d["settings"]["teacher"], expected), "mislabelled executor control")


def check_receipt(audit, ledger, events):
    report, build = audit["report"], audit["release"]
    require(audit["confirmation"] == "HOLD" and same(audit["resume_starts"], 0)
            and audit["ledger"] == ledger and report["profile"] == build["profile"] == "release"
            and build["clean"] is True and build["submodule_clean"] is True
            and build["civvis_commit"] == causes.PIN and build["features"] == causes.FEATURES,
            "missing clean release audit")
    # These are the counts in the original release receipt. check_origins
    # additionally matches all four paths to direct simulator play.
    n = len(VARIANTS)
    require(report["role"] == "engineering" and same(report["cases"], 4*n)
            and same(report["observed_starts"], 8*n) and same(report["events"], events)
            and same(report["matched_controls_26"], 2*n) and same(report["matched_e0"], n),
            "incomplete engineering audit")


def native_paths():
    """Frozen engineering controls independently reproduced by av2_native_paths.rs."""
    data = (causes.ROOT / "tools/ttm/tests/fixtures/av2_native_paths.json").read_bytes()
    require(baseline.digest(data) == "964772d7e149d8ff59a712f354150b0c164547f4e3a49304b4ed6c5c43d440e3",
            "changed direct CIVVIS engineering controls")
    return {(r["seed"], r["seat"]): r for r in causes.decode(data)}


def check_native_path(path, key, summary, native):
    """Match reset, each seat's batch and the distinct turn-limit finalizer."""
    states = path["states"]
    require(same(summary, path["summary"]) and len(native) == len(states) - 1 == 7,
            "wrong native summary or batch count")
    for i, event in enumerate(native):
        terminal = i == 6
        expected = dict(
            schema="av2.event/1", arm="N", origin="observed", key=key, sequence=i,
            turn=i // 2 + 1, seat=path["seat"] if terminal else i % 2,
            source="boundary" if terminal else "ai_log", status="terminal" if terminal else "ai_batch",
            end_cause="turn_cap" if terminal else None, before=states[i], after=states[i + 1],
            decision=0, plan=None, frame=None, parent=None, order_offset=0, action=None,
            prefix_len=0, index=None, full_rank=None, refused=None, error=None,
            units=[], queues=[], resources=[], captures=[],
        )
        require(same(event, expected),
                f"native boundary {i} differs from direct CIVVIS play")


def check_origins(cases):
    """Match each executor start to N, and N to direct play and its peers."""
    paths = native_paths()
    controls = {}
    for (variant, seed, seat), case in cases.items():
        row, events = case["row"], case["events"]
        key = dict(study="engineering", seed=seed, seat=seat, opp="Basic", free_cities="Basic",
                   max_turns=3, fog_honest=True, replicate=0, opponent_seed_salt=0)
        mode = row["executor"]
        require(variant in VARIANTS and uint(seed) and seed in SEEDS and uint(seat) and seat in (0, 1)
                and row["variant"] == variant and mode == variant[2] and same(row["key"], key)
                and {e["arm"] for e in events} == {"N", mode}
                and all(same(e["key"], key) for e in events), "wrong engineering controls")
        native = [e for e in events if e["arm"] == "N"]
        check_native_path(paths[seed, seat], key, row["native"], native)
        first = next(e for e in events if e["arm"] == mode)
        require(same(first["sequence"], 0) and same(native[0]["sequence"], 0)
                and same(native[0]["before"], first["before"]), "executor reset differs from native")
        identity = fingerprint([row["native"], native])
        require(controls.setdefault((seed,seat),identity) == identity, "native drift across executor treatments")
        counters = row["ttm_detail"]["counters"]
        require(same(counters.get("labels_checked", 0), row["coverage"]["decisions"])
                and same(counters.get("unencoded_choices", 0), 0), "incomplete M label evidence")


def audited_cases(root):
    """Require a prior release audit. Never accept the debug or v2 histories."""
    audit = causes.read(root / "coordinator-audit.json")
    protocol = causes.read(root / "protocol.json")
    split = causes.sha(root / "split.json")
    require(same(protocol["initializer"], audit["release"]), "wrong release initializer")
    cases = {}
    for manifest in sorted((root / "executor").glob("*/run.json")):
        name = manifest.parent.name
        spec = causes.read(manifest)
        d = spec["design"]
        verify_design(d)
        require(name == causes.sha(manifest) and spec["command"] == "executor" and same(spec["workers"], 1)
                and spec["schema"] == "av2.run/1" and spec["split_sha256"] == split
                and spec["protocol_sha256"] == causes.digest(protocol)
                and spec["build_sha256"] == causes.digest(spec["build"])
                and spec["design_sha256"] == causes.digest(d) and same(d["modes"], [True])
                and spec["executor_sha256"] == causes.digest([spec["build"]["repo_commit"],
                                                             d["executor"], d["settings"]])
                and same(spec["seeds"], list(SEEDS)) and same(spec["build"], audit["release"])
                and same(d["settings"]["starts"], d["arms"]), "unbound engineering run")
        for seed in SEEDS:
            folder = manifest.parent / str(seed)
            expected = {f: causes.sha(folder / f) for f in
                        ("events.jsonl", "outcomes.jsonl", "uses.jsonl", "samples.jsonl")}
            require(same(causes.read(folder / "sha256.json"), expected)
                    and not (folder / "samples.jsonl").stat().st_size, "corrupt executor shard")
            events = list(causes.lines(folder / "events.jsonl"))
            rows = list(causes.lines(folder / "outcomes.jsonl"))
            keys = [r["key"] for r in rows]
            require(len(rows) == 2 and same(keys, list(causes.lines(folder / "uses.jsonl")))
                    and all(any(same(e["key"], k) for k in keys) for e in events), "detached evidence")
            for seat, r in enumerate(rows):
                key = r["key"]
                ident = (d["variant"], seed, seat)
                require(ident not in cases and same(ident, (r["variant"], key["seed"], key["seat"]))
                        and key["study"] == "engineering" and key["fog_honest"] is True
                        and key["max_turns"] == 3 and r["executor"] == d["executor"]
                        and r["run_sha256"] == name, "invalid case identity")
                cases[ident] = dict(row=r, events=[e for e in events if same(e["key"], key)])
    check_receipt(audit, causes.sha(root / "ledger.jsonl"), sum(len(c["events"]) for c in cases.values()))
    require(set(cases) == set(product(VARIANTS, SEEDS, range(2))), "incomplete engineering grid")
    require(fingerprint([cases[k] for k in sorted(cases)]) == audit["report"]["gameplay_and_reports_sha256"],
            "executor evidence changed since audit")
    check_origins(cases)
    for case in cases.values():
        turn_receipts.validate_path(case["row"], case["events"])
    return cases


def engineering_execution(cases):
    """Use the same counter definitions for the short M runs as the full screen."""
    treatments = contrast_plan()["variants"]
    return {name:execution.summarize([cases[name,seed,seat]["row"] for seed in SEEDS for seat in range(2)],
                                     treatments["M" if name == LEGACY else name])
            for name in VARIANTS}


def transcript(case):
    r = case["row"]
    ordered = [e for e in case["events"] if e["arm"] == r["executor"]]
    causes.check_events(r["key"], r["executor"], ordered, executor_report=bool(r["coverage"]["turns"]))
    choices, reports, automatic = [], {}, []
    # Variant identity comes only from the audited outcome row. Retain it on
    # in-memory choices so later prefix and replan comparisons use the same K.
    comparison = r["key"].get("study") == "screen1"
    if comparison:
        _comparison_limit(r["variant"], r["executor"])
    for event in ordered:
        require("comparison_variant" not in event, "unexpected treatment override")
        if comparison and event["index"] is not None:
            event = dict(event, comparison_variant=r["variant"])
        if menu(event) is not None:
            require(event["decision"] == len(choices), "nonsequential choice")
            choices.append(dict(event, automatic_before=automatic))
            automatic = []
        elif event["status"] == "teacher_turn":
            report = causes.fields(event)["executor"][1]
            turn = event["turn"]
            require(turn not in reports and report["turn"] == turn, "report join")
            reports[turn] = report
        elif event["status"] != "terminal":
            automatic.append({k: event[k] for k in
                              ("turn", "seat", "action", "before", "after", "source", "refused")})
    require(len(choices) == r["coverage"]["decisions"] and len(reports) == r["coverage"]["turns"]
            and sum(t["plans"] - 1 for t in reports.values()) == r["ttm_detail"]["replans"],
            "incomplete executor history")
    return choices, reports


def verified_transcript(case):
    """Bind observed choices to the registered treatment before comparing planners."""
    row = case["row"]
    name, study = row["variant"], row["key"]["study"]
    if study == "engineering":
        require(name in VARIANTS, "unknown engineering treatment")
        if name == LEGACY:
            name = "M"
    else:
        require(study == "screen1", "wrong comparison study")
    settings = contrast_plan()["variants"].get(name)
    require(settings and settings["profile"] in ("F", "M"), "wrong comparison treatment")
    decisions, reports = transcript(case)
    execution.validate_reports(row, settings, reports)
    turn_receipts.validate(row, decisions, reports, settings)
    return decisions, reports


def diagnose(cases):
    require(set(cases) == set(product(VARIANTS, SEEDS, range(2))), "incomplete engineering grid")
    records, splits = [], []
    counts = {arm: Counter() for arm in ("legacy", "zero", "peer")}
    histories = {k: verified_transcript(case) for k, case in cases.items()}
    for (variant, seed, seat), history in sorted(histories.items()):
        if variant == LEGACY:
            continue
        mode = variant[2]
        peer = "V" if mode == "R" else "R"
        refs = {"legacy": LEGACY, "zero": f"M-{mode}-0-checkpoint",
                "peer": variant.replace(f"M-{mode}-", f"M-{peer}-")}
        controls = {}
        row = cases[variant, seed, seat]["row"]
        for arm, name in refs.items():
            other = cases[name, seed, seat]["row"]
            require(same(row["key"], other["key"]) and same(row["native"], other["native"]),
                    "unmatched native control")
            controls[arm] = histories[name, seed, seat]
        if mode == "R":
            splits.append(dict(left_variant=variant, right_variant=refs["peer"], seed=seed, seat=seat,
                               **first_split(history, controls["peer"])))
        for record in frames(history, controls):
            for arm in refs:
                counts[arm][record[arm]["relation"]] += 1
            records.append(dict(variant=variant, seed=seed, seat=seat, controls=refs,
                                zero_matched_memory=not variant.endswith("-fresh"), **record))
    return dict(scope="engineering", promotion="HOLD", cases=len(cases), extra_plans=len(records),
                recovered=sum(r["recovered"] for r in records), relations=counts, records=records,
                peer_splits=splits)


def compare_engineering(previous, current):
    """Compare two audited M releases. Left is the prior history at the same key."""
    def native(case):
        row = case["row"]
        return fingerprint([row["native"], row["native_detail"],
                            [e for e in case["events"] if e["arm"] == "N"]])

    keys = sorted(product(VARIANTS, SEEDS, range(2)))
    require(set(previous) == set(current) == set(keys), "incomplete engineering grid")
    check_origins(previous)
    check_origins(current)
    changes = []
    for k in keys:
        left, right = previous[k], current[k]
        a, b = verified_transcript(left), verified_transcript(right)
        before, after = fingerprint(left), fingerprint(right)
        if before == after:
            continue
        require(native(left) == native(right), "native control changed between releases")
        changes.append(dict(case=k, previous_sha256=before, current_sha256=after,
                            summary_changed=not same(left["row"]["ttm"], right["row"]["ttm"]),
                            reports_changed=fingerprint(a[1]) != fingerprint(b[1]),
                            first_split=first_split(a, b)))
    return dict(schema="task28.engineering-comparison/1", promotion="HOLD",
                previous_sha256=fingerprint([previous[k] for k in keys]),
                current_sha256=fingerprint([current[k] for k in keys]),
                unchanged=len(keys)-len(changes), changes=changes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    parser.add_argument("--root", type=Path)
    action.add_argument("--historical", action="store_true", help="Frozen C controls only.")
    action.add_argument("--contrast-plan", action="store_true", help="Proposed lab comparisons only. No maps or games.")
    action.add_argument("--reconcile", type=Path, metavar="ARCHIVES", help="Compare frozen Task 24 and 25 results.")
    action.add_argument("--faith", action="store_true", help="Read the two historical local probes from complete M shards.")
    action.add_argument("--faith-fixture", action="store_true",
                        help="Check the guarded engineering test's Rust/Python purchase records.")
    action.add_argument("--faith-continuations", action="store_true",
                        help="Also require matched legacy, zero-budget and one-replan outcomes.")
    action.add_argument("--engineering", action="store_true",
                        help="Task 28 engineering only. Fresh vs zero also changes planner memory.")
    action.add_argument("--compare-engineering", type=Path, metavar="PRIOR",
                        help="Compare two audited engineering releases. Exit 1 for changed histories.")
    args = parser.parse_args()
    fixture = args.faith_fixture or args.faith_continuations
    comparing = args.compare_engineering is not None
    if (args.engineering or args.faith or fixture or comparing) != (args.root is not None):
        parser.error("Supply --root only for engineering comparisons, engineering runs and faith checks")
    if fixture:
        result = faith.engineering_fixture(args.root, continuations=args.faith_continuations)
    elif args.faith:
        result = faith.report(args.root)
    elif args.reconcile is not None:
        result = reconcile(args.reconcile)
    elif args.contrast_plan:
        result = contrast_plan()
    elif args.historical:
        result = historical()
    elif comparing:
        prior = args.compare_engineering
        require(prior.resolve() != args.root.resolve(), "expected two engineering releases")
        result = compare_engineering(audited_cases(prior), audited_cases(args.root))
        result["previous_audit"] = causes.sha(prior / "coordinator-audit.json")
        result["current_audit"] = causes.sha(args.root / "coordinator-audit.json")
    else:
        cases = audited_cases(args.root)
        result = diagnose(cases)
        result["execution"] = engineering_execution(cases)
        result["audit_sha256"] = causes.sha(args.root / "coordinator-audit.json")
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    if comparing and result["changes"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
