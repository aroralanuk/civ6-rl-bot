"""Locked paired inference for AV2. No simulation, case allocation or Rust envelope.

Task 49 projects its verified shards to one dict per N vs X pair. Each dict
has the shared CaseKey under 'case', executor X-L/X-V (optional diagnostic
X-R), contract, repo_commit, civvis_commit, binary SHA-256 as 'build',
profile_sha256, max_decisions and 'native'/'ttm' summaries. Summaries have
winner, teacher verdict, turn, and teacher-first score, cities and power.
Use registered(rows) for A-D, power.estimate(rows, roster) for P-A/P-C,
and confirmation(rows, roster) for H-A/H-C. The caller supplies the already
authorized roster. These formulas cannot certify custody or engineering gates.

historical reads only the frozen /2 files. Its exit code certifies reproduction,
not readiness. registered accepts normalized JSONL and returns the gate code.
"""

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys
from types import MappingProxyType

import numpy as np

from scripts import ttm_stats as stats


GATES_SHA256 = "c03113d98a89e15f0e1b45993a79d06e128d195b9c505a29c0585a63c6a5ad6c"
ROOT = Path(__file__).resolve().parents[2]


def _freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(map(_freeze, value))
    return value


def _load_spec():
    data = Path(__file__).with_name("gates.json").read_bytes()
    if sha256(data).hexdigest() != GATES_SHA256:
        raise ValueError("gate specification digest mismatch")
    spec = json.loads(data)
    if (spec["civvis_commit"] != stats.CIVVIS or spec["margin_pp"] != stats.MARGIN_PP
            or spec["bootstrap"]["resamples"] != stats.RESAMPLES):
        raise ValueError("registered settings drifted")
    return _freeze(spec)


try:
    SPEC = _load_spec()
except (OSError, ValueError) as error:
    if __name__ != "__main__":
        raise
    print(f"integrity HOLD: {error}", file=sys.stderr)
    sys.exit(2)

MARGIN = SPEC["margin_pp"] / 100
ENDPOINTS = ("civvis", "military")
CASE_FIELDS = {"study", "seed", "seat", "fog_honest", "replicate", "opponent_seed_salt",
               "opp", "free_cities", "max_turns"}
ARM_FIELDS = {"winner", "verdict", "turn", "score", "cities", "power"}
FIELDS = {"case", "executor", "contract", "repo_commit", "civvis_commit", "build",
          "profile_sha256", "max_decisions", "native", "ttm"}


def _unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("duplicate JSON field")
    return obj


def read_jsonl(path):
    with Path(path).open() as stream:
        for line in stream:
            yield json.loads(line, object_pairs_hook=_unique)


def _fields(obj, names, label):
    if not isinstance(obj, dict) or obj.keys() != names:
        raise ValueError(f"{label}: expected exactly {sorted(names)}")


def _integer(value, field, allowed):
    if type(value) is not int or value not in allowed:
        raise ValueError(f"invalid {field} {value!r}")


def _validate_arm(arm, seat, turns, name):
    _fields(arm, ARM_FIELDS, name)
    winner = arm["winner"]
    if winner is not None:
        _integer(winner, f"{name}.winner", (0, 1))
    verdict = arm["verdict"]
    _integer(verdict, f"{name}.verdict", range(7))
    # Mirror domination::verdict::classify. A teacher eliminated at the cap
    # can have a loss even though CIVVIS declares no winner.
    possible_winners = (
        (seat,),            # MilitaryCapitalWin
        (1 - seat, None),   # MilitaryCapitalLoss
        (None,),            # DrawTurnCap
        (0, 1),             # UnfoundedCapitalEnd
        (seat,),            # PeacefulTransferEnd
        (None,), (None,),   # PolicyStall, OpponentStall
    )
    if winner not in possible_winners[verdict]:
        raise ValueError(f"{name}.winner disagrees with verdict {verdict}")
    _integer(arm["turn"], f"{name}.turn", range(1, turns + 2))
    if verdict == 2 and arm["turn"] != turns + 1:
        raise ValueError(f"{name}.turn disagrees with DrawTurnCap")
    for field in ("score", "cities", "power"):
        pair = arm[field]
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError(f"invalid {name}.{field}")
        for x in pair:
            if field == "score":
                _integer(x, f"{name}.score", range(-(2**63), 2**63))
            elif field == "cities":
                _integer(x, f"{name}.cities", range(2**64))
            elif type(x) not in (int, float) or not math.isfinite(x) or x < 0:
                raise ValueError(f"invalid {name}.power")


def _validate_case(case, rosters):
    _fields(case, CASE_FIELDS, "case")
    study = case["study"]
    if not isinstance(study, str) or study not in rosters:
        raise ValueError(f"unexpected study {study!r}")
    design = SPEC["studies"][study[-1]]
    seed, seat, rep = case["seed"], case["seat"], case["replicate"]
    _integer(seed, "seed", rosters[study])
    _integer(seat, "seat", (0, 1))
    _integer(rep, "replicate", range(design["replicates"]))
    _integer(case["max_turns"], "max_turns", (design["max_turns"],))
    if type(case["fog_honest"]) is not bool:
        raise ValueError("invalid fog_honest")
    if case["opp"] != design["opp"] or case["free_cities"] != "Basic":
        raise ValueError("wrong opp or free_cities")
    salt = rep
    if study in ("P-A", "H-A"):
        domain = 0xB2 if study == "P-A" else 0xB3
        word = (domain << 56) | (seed << 8) | (seat << 4) | rep
        salt = word ^ seed ^ (1 - seat)
    _integer(case["opponent_seed_salt"], "opponent_seed_salt", (salt,))
    return study, "fog" if case["fog_honest"] else "full", (seed, seat, rep)


def _rosters(phase, roster):
    if phase in ("historical", "registered"):
        maps = dict(A=stats.DEV, B=stats.DEV, C=stats.DEV, D=stats.CALIBRATION)
        if any(len(seeds) != SPEC["studies"][key]["maps"] for key, seeds in maps.items()):
            raise ValueError("registered map counts drifted")
        return maps
    if phase == "pilot":
        prefix, size, eligible = "P", SPEC["power"]["pilot_maps"], range(760000, 770000)
    elif phase == "confirmation":
        prefix, size, eligible = "H", SPEC["confirmation"]["maps"], range(800000, 900000)
    else:
        raise ValueError("unknown phase")
    if roster is None:
        raise ValueError("missing authorized roster")
    seeds = list(roster)
    for seed in seeds:
        _integer(seed, "roster seed", eligible)
    if len(seeds) != size or len(set(seeds)) != size:
        raise ValueError(f"expected {size} distinct authorized roster seeds")
    return {f"{prefix}-{study}": set(seeds) for study in "AC"}


def _validate(rows, phase, roster=None):
    """Require one build, a fixed cross product, and identical N across executors."""
    historical = phase == "historical"
    source = SPEC["historical"] if historical else SPEC
    fields = FIELDS - {"profile_sha256"} if historical else FIELDS
    rosters = _rosters(phase, roster)
    comparisons = {"full/M", "fog/M"} if historical else set(SPEC["comparisons"])
    sizes = {"repo_commit": 40, "build": 16} if historical else {
        "repo_commit": 40, "build": 64, "profile_sha256": 64,
    }
    identity = {k: source[k] for k in sizes} if historical else {}
    cells, native = {}, {}
    for row in rows:
        _fields(row, fields, "pair")
        if row["contract"] != source["contract"] or row["civvis_commit"] != stats.CIVVIS:
            raise ValueError("wrong contract or civvis_commit")
        _integer(row["max_decisions"], "max_decisions", (0,))
        for name, size in sizes.items():
            value = row[name]
            if (not isinstance(value, str) or len(value) != size or not re.fullmatch("[0-9a-f]+", value)
                    or identity.setdefault(name, value) != value):
                raise ValueError(f"invalid or mixed {name}")

        case = row["case"]
        study, mode, index = _validate_case(case, rosters)
        executor = row["executor"]
        comparison = f"{mode}/{executor}"
        if not historical and executor == SPEC["diagnostic_executor"]:
            comparisons.add(comparison)
        if comparison not in comparisons:
            raise ValueError(f"invalid executor for {mode}")
        cell = cells.setdefault((study, comparison), {})
        if index in cell:
            raise ValueError(f"duplicate pair in {study}/{comparison}")
        for name in ("native", "ttm"):
            _validate_arm(row[name], case["seat"], case["max_turns"], name)
        if native.setdefault((study, mode, index), row["native"]) != row["native"]:
            raise ValueError("native outcome changed across executors")
        cell[index] = row

    ordered = {}
    for study, seeds in rosters.items():
        expected = len(seeds) * 2 * SPEC["studies"][study[-1]]["replicates"]
        for comparison in sorted(comparisons):
            key = study, comparison
            cell = cells.get(key, {})
            # All coordinates are in range and unique, so cardinality proves completeness.
            if len(cell) != expected:
                raise ValueError(f"incomplete {study}/{comparison}: {len(cell)}/{expected} pairs")
            ordered[key] = [cell[index] for index in sorted(cell)]
    return ordered


def joint(*statuses):
    if not statuses or any(s not in ("PASS", "FAIL", "INCONCLUSIVE") for s in statuses):
        raise ValueError("missing or unknown gate status")
    if "FAIL" in statuses:
        return "FAIL"
    return "INCONCLUSIVE" if "INCONCLUSIVE" in statuses else "PASS"


def exit_code(status):
    return {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 1}.get(status, 2)


def adjudicate(a, c, d):
    joint(a, c, d)  # Reject unknowns even when calibration is not invoked.
    return dict(registered=joint(a, d if c == "INCONCLUSIVE" else c), replication=d)


def _above(interval, threshold):
    _, lo, hi = interval
    if lo > threshold:
        return "PASS"
    return "FAIL" if hi <= threshold else "INCONCLUSIVE"


def checks(native, candidate, delta, retention=None):
    """Shared scalar decision rule for observed and simulated cells.

    Inputs are per-map win counts and unrounded (mean, low, high) triples
    in proportions, each with CIVVIS then military. Retention is H-only.
    """
    result = {"equivalence": stats.classify(delta[0][1:], MARGIN)}
    h = SPEC["confirmation"]
    for i, name in enumerate(ENDPOINTS):
        n, t = int(native[:, i].sum()), int(candidate[:, i].sum())
        floor = t > 0 and 100 * t >= SPEC["count_percent"] * n
        result[name + "_count"] = ("PASS" if floor else "FAIL") if n else "INCONCLUSIVE"
        if retention is not None:
            supported = np.count_nonzero(native[:, i]) >= h["native_maps"]
            enough = np.count_nonzero(candidate[:, i]) >= h["candidate_maps"]
            result[name + "_support"] = ("PASS" if enough else "FAIL") if supported else "INCONCLUSIVE"
            result[name + "_retention"] = _above(retention[i], 0) if supported else "INCONCLUSIVE"
    if retention is not None:
        result["military_delta"] = _above(delta[1], -MARGIN)
    return result


def indicators(rows):
    """Return [arm, map, seat/replicate, endpoint] signed integer indicators."""
    width = 2 * SPEC["studies"][rows[0]["case"]["study"][-1]]["replicates"]
    pairs = [[(r[arm]["winner"] == r["case"]["seat"], r[arm]["verdict"] == 0)
              for r in rows] for arm in ("native", "ttm")]
    return np.asarray(pairs, dtype=np.int8).reshape(2, -1, width, 2)


def _endpoint(n, t, delta, retention, p_value):
    diff = t - n
    plus, minus = int((diff == 1).sum()), int((diff == -1).sum())
    native, candidate, retained = int(n.sum()), int(t.sum()), int((n * t).sum())
    discordant = int(np.count_nonzero(diff.any(axis=1)))
    result = dict(native=native, candidate=candidate, native_maps=int(n.any(axis=1).sum()),
                  candidate_maps=int(t.any(axis=1).sum()), retained=retained, lost=minus,
                  replacement=plus, neither=n.size - retained - plus - minus,
                  native_rate=native / n.size, candidate_rate=candidate / n.size,
                  count_ratio=candidate / native if native else None,
                  conditional_retention=retained / native if native else None,
                  discordant_maps=discordant, delta_pp=[100 * x for x in delta],
                  retention_pp=[100 * x for x in retention], sign_flip=p_value,
                  mcnemar=stats.mcnemar(plus, minus),
                  tango_pp=[100 * x for x in stats.tango(plus, minus, n.size)])
    if not discordant:
        result["zero_discordance_upper"] = 1 - .05 ** (1 / len(n))
    return result


def _summary_rows(rows):
    # ttm_stats expects the original flat teacher seat and teacher-first arrays.
    return [dict(seat=r["case"]["seat"], native=r["native"], ttm=r["ttm"]) for r in rows]


def _summarize(rows):
    """Evaluate a single validated, sorted cell. Keep every component visible."""
    study = rows[0]["case"]["study"]
    diagnostic = study == "B" or rows[0]["executor"] == SPEC["diagnostic_executor"]
    n, t = indicators(rows)
    flat = _summary_rows(rows)
    wins = stats.win_summary(flat, len(n), MARGIN, diagnostic)
    military = t[..., 1] - n[..., 1]
    delta = [(wins.mean, wins.low, wins.high), stats.interval(military)]
    retention = [[x / 2 for x in stats.interval(d)] for d in (2 * n * t - n).transpose(2, 0, 1)]
    p_values = wins.p_value, stats.sign_flip(military)
    result = dict(maps=len(n), pairs=len(rows), warning=wins.warning)
    for i, name in enumerate(ENDPOINTS):
        result[name] = _endpoint(n[..., i], t[..., i], delta[i], retention[i], p_values[i])
    if study.endswith("A"):
        inputs = {c["seed"] ^ c["opponent_seed_salt"] ^ (1 - c["seat"])
                  for c in (r["case"] for r in rows)}
        result["random_inputs"] = len(inputs)
        if study != "A" and len(inputs) != len(rows):
            raise ValueError("aliased Random inputs")

    if study == "B":
        leads = {f: list(stats.lead_interval(flat, len(n), f)) for f in ("score", "cities", "power")}
        mean, threshold, warning = stats.score_diagnostic(flat, leads["score"][2])
        result.update(leads=leads, native_mean_score=mean, score_threshold=threshold,
                      score_diagnostic=warning)
    if diagnostic:
        return dict(result, registered="DIAGNOSTIC", status="DIAGNOSTIC")

    rules = checks(n.sum(axis=1), t.sum(axis=1), delta,
                   retention if study.startswith("H-") else None)
    capability = joint(*(value for key, value in rules.items() if key != "equivalence"))
    zero = stats.interval(-n[..., 0])
    targets = SPEC["aspirations_only"]
    ratio = result["military"]["count_ratio"]
    result["aspirations"] = dict(gap=bool(abs(wins.mean) <= targets["max_gap_pp"] / 100),
                                 military=None if ratio is None else ratio >= targets["min_military_ratio"])
    result.update(registered=rules["equivalence"], capability=capability, checks=rules,
                  status=joint(*rules.values()), zero_delta_pp=[100 * x for x in zero],
                  zero_status=stats.classify(zero[1:], MARGIN))
    return result


def _report(ordered):
    cells = {f"{study}/{comparison}": _summarize(rows)
             for (study, comparison), rows in ordered.items()}
    first = next(iter(ordered.values()))[0]
    result = {key: first[key] for key in ("contract", "build", "repo_commit", "civvis_commit")}
    if "profile_sha256" in first:
        result["profile_sha256"] = first["profile_sha256"]
    result.update(gates_sha256=GATES_SHA256, cells=cells)
    if first["case"]["study"].startswith("H-"):
        result["status"] = joint(*(c["status"] for c in cells.values() if c["status"] != "DIAGNOSTIC"))
        return result

    comparisons = {}
    for study, comparison in ordered:
        if study != "A" or comparison.endswith("/X-R"):
            continue
        required = [cells[f"{s}/{comparison}"] for s in "ACD"]
        layers = adjudicate(*(cell["registered"] for cell in required))
        layers["capability"] = joint(*(cell["capability"] for cell in required))
        comparisons[comparison] = layers
    result["comparisons"] = comparisons
    for layer in ("registered", "replication", "capability"):
        result[layer] = joint(*(c[layer] for c in comparisons.values()))
    result["status"] = joint(result["registered"], result["replication"], result["capability"])
    return result


def registered(rows):
    return _report(_validate(rows, "registered"))


def confirmation(rows, roster):
    return _report(_validate(rows, "confirmation", roster))


def _historical_pairs():
    """Project /2 with its actual contract and its fixed, implicit design."""
    for study, (filename, digest) in SPEC["historical"]["files"].items():
        path = ROOT / "results" / filename
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"{filename}: historical digest mismatch")
        for row in read_jsonl(path):
            case = {k: row[k] for k in ("seed", "seat", "fog_honest", "replicate", "opp", "max_turns")}
            case.update(study=study, opponent_seed_salt=case["replicate"], free_cities="Basic")
            yield dict(case=case, executor="M", max_decisions=0,
                       **{k: row[k] for k in ("contract", "civvis_commit", "build", "repo_commit",
                                             "native", "ttm")})


def _verify_historical(cell, new, old, maps, diagnostic):
    # First check the sorted pair identities and both unrounded inputs.
    for pair, original in zip(new, old, strict=True):
        if (any(pair["case"][k] != original[k] for k in ("seed", "seat", "replicate", "fog_honest"))
                or any(pair[arm] != original[arm] for arm in ("native", "ttm"))):
            raise ValueError("historical pair mismatch")
    legacy = stats.win_summary(old, maps, MARGIN, diagnostic)
    plus, minus = legacy.plus, legacy.minus
    expected = dict(native=legacy.native, candidate=legacy.ttm, sign_flip=legacy.p_value,
                    replacement=plus, lost=minus, mcnemar=stats.mcnemar(plus, minus),
                    tango_pp=[100 * x for x in stats.tango(plus, minus, len(old))],
                    delta_pp=[100 * x for x in (legacy.mean, legacy.low, legacy.high)])
    if (cell["registered"] != legacy.status or cell["warning"] != legacy.warning
            or any(cell["civvis"][k] != v for k, v in expected.items())):
        raise ValueError("historical win summary mismatch")
    for arm, field in (("native", "native"), ("ttm", "candidate")):
        if cell["military"][field] != sum(r[arm]["verdict"] == 0 for r in old):
            raise ValueError("historical military count mismatch")
    if diagnostic:
        for field in ("score", "cities", "power"):
            if cell["leads"][field] != list(stats.lead_interval(old, maps, field)):
                raise ValueError(f"historical {field} lead mismatch")
        score = stats.score_diagnostic(old, cell["leads"]["score"][2])
        if score != (cell["native_mean_score"], cell["score_threshold"], cell["score_diagnostic"]):
            raise ValueError("historical score warning mismatch")


def historical():
    ordered = _validate(_historical_pairs(), "historical")
    report = _report(ordered)
    count = 0
    for study, (filename, _) in SPEC["historical"]["files"].items():
        _, _, maps, old = stats.read_study(ROOT / "results" / filename)
        for fog, comparison in ((False, "full/M"), (True, "fog/M")):
            rows = [r for r in old if r["fog_honest"] == fog]
            cell = report["cells"][f"{study}/{comparison}"]
            _verify_historical(cell, ordered[study, comparison], rows, len(maps), study == "B")
            count += 1
    return dict(report, identical_cells=count)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("historical").add_argument("--root", type=Path, required=True)
    commands.add_parser("registered").add_argument("pairs", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "historical":
            report = historical()
            data = json.dumps(report, sort_keys=True, indent=2, allow_nan=False)
            with (args.root / "historical.json").open("x") as output:
                print(data, file=output)
            print(f"Identical historical cells {report['identical_cells']}, gates.json SHA-256 {GATES_SHA256}")
            return 0
        report = registered(read_jsonl(args.pairs))
        print(json.dumps(report, sort_keys=True, allow_nan=False))
        return exit_code(report["status"])
    except (ValueError, OSError, KeyError, TypeError, OverflowError) as exc:
        print(f"integrity HOLD: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
