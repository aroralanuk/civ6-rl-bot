"""Cross-check the public historical C controls for Task 29 without a simulator."""

import argparse
from collections import Counter
import csv
import hashlib
import io
import json
import math
from pathlib import Path


_ROOT = Path(__file__).resolve().parents[2] / "results/action_v2"
_CAUSES = "causes-078e38dd0d4b/"
# Pin the reviewed bytes independently of each directory's own inventory.
_FILES = {
    "baseline": ("reproduce-2e0f66d00ae4/manifest.json",
                 "026ed561649285c35de179352ad0a3db45ba804776eb097577f1079c80934443"),
    "controls": ("controls-34e139886c4f/manifest.json",
                 "bf200f55930fab4f9c05289096c8c82d18e01163601aca9166ed468a2c521e07"),
    "historical": ("reconciliation-e5fd489a7786/reconciliation.json",
                   "e5fd489a7786e5d7a6b5061a247cb06567a3488c9a6a6cd9b14ffe09680a0747"),
    "run": (_CAUSES + "run.json", "078e38dd0d4b7e6f75cf9895aefc80d150e035016bff340d072428ddcb152092"),
    "matrix": (_CAUSES + "matrix.json", "112f09edb77bfb6660c0ddb41e3f40dca8e65f78efbe93cb1266f1c13ca087e7"),
    "summary": (_CAUSES + "summary.json", "873e70043b08fee85a772c41080947caaf944f07604d90e83395cceca22daf60"),
    "cases": (_CAUSES + "interventions.csv", "9223c366c229bb7eaf75653cb1bcfc8e559bde1279030588596d5d2ed450ad9e"),
    "misses": (_CAUSES + "melee.csv", "8e1433caf05a3e6a486a12e8bd8c9a2b77c87849741151a6a986b0232186ce27"),
    "effects": ("effects-a13d728/retention.json",
                "d5b2a3fe8956b3acf8ffdc433f906239a6cf7cca439610bd632d0feb6b47d2a9"),
}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _match(actual, expected, label):
    # In particular, a boolean is not a seat or a count.
    _require(json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True), f"mismatch in {label}")


def _load():
    raw = {}
    for name, (relative, digest) in _FILES.items():
        path = _ROOT / relative
        _require(path.resolve() == path and path.is_file(), f"expected local file {relative}")
        raw[name] = path.read_bytes()
        _require(hashlib.sha256(raw[name]).hexdigest() == digest, f"SHA-256 mismatch for {relative}")
    return {name: list(csv.DictReader(io.StringIO(body.decode()), strict=True))
            if _FILES[name][0].endswith(".csv") else json.loads(body) for name, body in raw.items()}


def _bind(data):
    baseline, controls, old = data["baseline"], data["controls"], data["historical"]
    run, matrix, summary = data["run"], data["matrix"], data["summary"]
    spec = baseline["original_spec_fields"]
    _require(baseline["run_sha256"] == old["task24"] and controls["run_sha256"] == old["task25"]
             and spec["base"]["head"] == old["base"] == controls["base"]
             and spec["base"]["pin"] == old["pin"] == controls["pin"] == matrix["pin"] == run["build"]["civvis_commit"]
             and spec["rules_fingerprint"] == run["build"]["rules_fingerprint"]
             and spec["history_sha256"] == old["history_sha256"] == matrix["historical_sha256"]
             == controls["controls"]["comparison"]["historical_sha256"]
             and matrix["historical_controls_sha256"] == _FILES["historical"][1], "historical identity")
    for name in ("cases.jsonl", "ttm_basic_t250.jsonl"):
        _match(old["inputs"][name], baseline["outputs_sha256"][name], name)
    for name in ("pairs", "witnesses"):
        path = f"controls/{name}.jsonl"
        _require(controls[name + "_sha256"] == old["inputs"][path] == run["inputs_sha256"][path]
                 == matrix["inputs_sha256"][path], path)
    for report in (matrix, summary, data["effects"]["history"], data["effects"]["retention"]):
        _match(report["run_sha256"], _FILES["run"][1], "Task 27 run")
    _require(old["promotion"] == matrix["acceptance"] == matrix["confirmation"] == summary["confirmation"] == "HOLD"
             and baseline["confirmation"] == controls["confirmation"] == "HOLD"
             and matrix["upstream_clearance"] == "unverified", "development clearance changed")
    _match(run["seeds"], list(range(10000, 10050)), "C maps")
    _match(spec["settings"]["maps"], run["seeds"], "historical maps")
    _match(spec["settings"]["seats"], [0, 1], "historical seats")
    _match(run["design"]["modes"], [False, True], "teacher modes")


def _key(row):
    return int(row["seed"]), int(row["seat"])


def _check_actor(row):
    # Task 24's unit_missing also includes rival owners. Test actual absence
    # against the Task 27 observation separately, including live ID collisions.
    absent = row["observed_owner"] == ""
    _require(row["historical"] in ("unit_missing", "no_moves", "other")
             and row["real_error"] == row["view_error"]
             and (row["historical"] == "no_moves") == (row["real_error"] == "no moves left")
             and row["observed_owner"] in ("", row["seat"])
             and absent == (row["primary"] == "missing") == (row["historical"] == "unit_missing")
             and (not absent or not row["observed_unit"]), "inconsistent melee actor")
    if absent or row["origin"] == "buy":
        _require(row["planned_owner"] == row["seat"] and row["planned_unit"]
                 and 0 <= int(row["producer"]) < int(row["step"]), "detached projected actor")
        if row["origin"] == "buy":
            debit = float(row["projected_debit"])
            _require(row["currency"] in ("faith", "gold") and math.isfinite(debit) and debit > 0
                     and row["producer_executed"] == "False" and row["actual_debit"] == "0", "projected buy")
        else:
            _require(row["origin"] == "move" and row["producer_executed"] == "True"
                     and not row["currency"], "movement origin")


def _panels(data):
    grid = [(seed, seat) for seed in data["run"]["seeds"] for seat in (0, 1)]
    _match([(r["seed"], r["seat"]) for r in data["historical"]["fog"]], grid, "historical fog keys")
    cases, misses = {}, {}
    for mode in ("full", "fog"):
        rows = [r for r in data["cases"] if r["mode"] == mode]
        _match([_key(r) for r in rows], grid, f"{mode} pairs")
        cases[mode] = dict(zip(grid, rows, strict=True))
        misses[mode] = {key: [] for key in grid}
    seen = set()
    for row in data["misses"]:
        mode, key, step = row["mode"], _key(row), int(row["step"])
        _require(mode in cases and key in cases[mode] and step >= 0 and (mode, key, step) not in seen,
                 "foreign or duplicate melee request")
        seen.add((mode, key, step))
        _check_actor(row)
        misses[mode][key].append(row)
    return cases, misses


def _melee(mode, cases, misses, data):
    total = Counter()
    historical = {_key(r): r["melee"] for r in data["historical"]["fog"]}
    for key, case in cases.items():
        requested, covered = int(case["attacks"]), int(case["covered"])
        reasons = Counter(m["historical"] for m in misses[key])
        _require(0 <= covered <= requested and requested - covered == len(misses[key]), f"melee {mode} {key}")
        counts = dict(requested=requested, covered=covered, missed=len(misses[key]), unit_missing=reasons["unit_missing"],
                      no_moves=reasons["no_moves"], other=reasons["other"])
        total.update(counts)
        if mode == "fog":
            _match(historical[key], counts, f"historical melee {key}")

    failed = [m for group in misses.values() for m in group]
    absent = [m for m in failed if not m["observed_owner"]]
    origins = Counter(m["currency"] or m["origin"] for m in absent)
    matrix, summary = data["matrix"]["modes"][mode], data["summary"]["modes"][mode]
    _match([matrix[k] for k in ("cases", "requested.attack", "covered.attack", "attack.missed", "attack.missing")],
           [len(cases), total["requested"], total["covered"], len(failed), len(absent)], f"{mode} matrix")
    _match(summary["cases"], len(cases), f"{mode} cases")
    checks = dict(requested=total["requested"], covered=total["covered"], missed=len(failed),
                  historical=Counter(m["historical"] for m in failed), absent=len(absent), absent_origins=origins)
    _match({k: summary["melee"][k] for k in checks}, checks, f"{mode} melee summary")
    if mode == "fog":
        _match(data["historical"]["melee"], total, "historical melee totals")
    return dict(total, absent=len(absent), absent_origins=dict(origins), absent_purchases=origins["faith"] + origins["gold"],
                absent_cases=len({_key(m) for m in absent}), absent_maps=len({m["seed"] for m in absent}),
                purchase_linked_misses=sum(m["origin"] == "buy" for m in failed))


def _retention(cases, misses, effects):
    published = effects["retention"]
    native = {k for k, row in cases.items() if row["native_verdict"] == "0"}
    menu = {k for k, row in cases.items() if row["menu_verdict"] == "0"}
    lost, replacements = native - menu, menu - native
    labels = {k: "with_misses" if misses[k] else "fully_covered" if int(row["attacks"]) else "no_requests"
              for k, row in cases.items()}
    groups = {name: {k for k in lost if labels[k] == name} for name in ("with_misses", "fully_covered", "no_requests")}
    groups.update(all=set(cases), lost=lost, zero_misses=lost - groups["with_misses"])
    panel = dict(pairs=len(cases), maps=len({seed for seed, _ in cases}), native_military=len(native),
                 menu_military=len(menu), lost=len(lost), retained=len(native & menu), replacement=len(replacements))
    _match(published["panel"], panel, "military retention")

    for name, keys in groups.items():
        counted = published["groups"][name]
        _match(counted["pairs"], len(keys), f"{name} pairs")
        _match(counted["coverage"]["attack"], [sum(int(cases[k][f]) for k in keys) for f in ("attacks", "covered")],
               f"{name} melee")
        _match(counted["missed_melee_by_birth"], Counter(m["origin"] for k in keys for m in misses[k]), f"{name} births")
        if name in ("fully_covered", "no_requests"):
            continue  # Historical arms combine these into zero_misses.
        group = effects["history"]["groups"][name]
        _match(group["keys"], sorted(keys), f"{name} keys")
        for arm, source, military in (("native", "native", native), ("control", "native", native), ("trace", "menu", menu)):
            board = [k for k in sorted(keys) if cases[k][source + "_winner"] == str(k[1])]
            _match(group["arms"][arm], dict(board=board, military=sorted(keys & military)), f"{name} {arm} wins")

    for name, keys in (("cases", lost), ("replacements", replacements)):
        rows = published[name]
        _match([(r["seed"], r["seat"]) for r in rows], sorted(keys), name)
        for key, row in zip(sorted(keys), rows, strict=True):
            case = cases[key]
            _match(row["melee"], labels[key], f"retention group {key}")
            coverage = [int(case["attacks"]), int(case["covered"])]
            _match(row["coverage"]["attack"], coverage, f"retention melee {key}")
            _match(row["missed_melee_by_birth"], Counter(m["origin"] for m in misses[key]), f"births {key}")
            for arm, source in (("N", "native"), ("M", "menu")):
                for field in ("turn", "winner", "verdict"):
                    raw = case[source + "_" + field]
                    _match(row[arm][field], int(raw) if raw else None, f"{arm} {field} {key}")
    return dict(panel, replacement_keys=[list(k) for k in sorted(replacements)],
                **{name: len(keys) for name, keys in groups.items() if name not in ("all", "lost")},
                lost_melee_misses=sum(len(misses[k]) for k in lost),
                lost_purchase_misses=sum(m["origin"] == "buy" for k in lost for m in misses[k]))


def _check(data):
    _bind(data)
    cases, misses = _panels(data)
    old = data["historical"]
    modes = {mode: dict(cases=len(rows), melee=_melee(mode, rows, misses[mode], data))
             for mode, rows in cases.items()}
    pairs = sum(m["cases"] for m in modes.values())
    _require(pairs == len(data["cases"]) == old["matched_pairs"], "unexpected pair count")
    retention = _retention(cases["fog"], misses["fog"], data["effects"])
    return dict(schema="task29.diagnosis-controls/1", scope="historical C development", promotion="HOLD",
                acceptance="HOLD", confirmation="HOLD", upstream_clearance="unverified", run_sha256=_FILES["run"][1],
                historical_controls_sha256=_FILES["historical"][1], pairs=pairs, historical_fog_pairs=len(old["fog"]),
                modes=modes, retention=retention, limits=[
                    "The public Task 24 comparison has per-key melee counts only for fog. Full mode uses Task 27 alone.",
                    "Historical unit_missing combines absent and rival-owned IDs after turn, K and refusal checks. "
                    "Only misses have individual rows. Covered requests use per-case totals.",
                    "Full records are required to check precedence, terminal hashes and producer links. Private AI "
                    "attempts remain unknown. Projected IDs and later misses cannot establish births or causes of losses.",
                    "Only native, unrestricted and legacy win keys are compared with Task 29. Upstream clearance "
                    "requires independent review. No screen, learning or confirmation is authorized."])


def verify():
    """Return a JSON-ready diagnosis or raise on any inconsistent compact input."""
    return _check(_load())


def main(argv=None):
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    print(json.dumps(verify(), sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
