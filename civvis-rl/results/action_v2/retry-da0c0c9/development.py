"""Reconcile the published C development review. The chains themselves are sealed."""
from collections import Counter
import csv
from hashlib import sha256
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[1]))
from scripts.av2 import causes as c, diagnosis_controls
from scripts.av2.causes import require, totals

REF = ROOT / "reference-6530ca21e623"
VIS = ROOT / "visibility-457ab36d6c73"
CLOSED = ROOT / "causes-078e38dd0d4b"
PRIOR = ROOT / "deployment-268b9ce/report.json"


def _checked(path, digest):
    require(path.resolve() == path and path.is_file(), f"expected local file {path}")
    body = path.read_bytes()
    require(sha256(body).hexdigest() == digest, f"SHA-256 mismatch for {path}")
    return body


def _inventory(folder, digest):
    lines = _checked(folder / "SHA256SUMS", digest).decode().splitlines()
    return {name: _checked(folder / name, expected) for expected, name in map(str.split, lines)}


def _visibility(blockers, report):
    """Match each original board difference once, before its distinct later log split."""
    pending = {(b["key"]["seed"], b["key"]["seat"], b["first"]["turn"], b["variant"]): b
               for b in blockers}
    rows = report["results"]
    require(len(pending) == len(blockers) == 62 and len(rows) == report["starts"] == 26
            and len({(r["seed"], r["seat"], r["turn"]) for r in rows}) == 26
            and Counter(r["reason"] for r in rows) == report["batches"], "visibility batches")
    early, later = Counter(), Counter()
    for row in rows:
        seed, seat, turn = row["seed"], row["seat"], row["turn"]
        exploration = ["/players/1/explored"] if (seed, seat, turn) == (10007, 1, 25) else []
        reason = "deferred_visibility_and_gameplay" if exploration else "deferred_visibility"
        require(row["reason"] == reason and row["gameplay"] == exploration and row["fallback"] is False
                and row["memory"] == [dict(field="remembered_tiles", seat=seat)]
                and set(row["arms"]) == row["later"].keys(), "visibility mechanism")
        for arm in row["arms"]:
            b = pending.pop((seed, seat, turn, arm), None)
            require(b and b["reason"] == "unknown_boundary" and b["key"]["fog_honest"] is False,
                    "unmatched visibility comparison")
            first, split = b["first"], row["later"][arm]
            require(first["status"] == "first_board_difference" and first["arm"] == arm
                    and first["seat"] == seat and first["order_offset"] + 1 == row["orders"]
                    and first["sequence"] < split["gap"] < split["split"] and turn < split["turn"],
                    "wrong batch offset or later split")
            early[f"{arm}.full.{reason}"] += 1
            later[split["mechanism"]] += 1
    require(not pending and early.total() == later.total() == 62, "unexplained visibility comparison")
    return early, later


def _reference(matrix):
    # Preserve both the initial HOLD and the subsequent development-only decision.
    _checked(ROOT / "menu-trials-066767ff3836/README.md",
             "4a77d182c7e482c0cfdfdc1460bcf28f481eff5f3e459bcc59ec5391966625cd")
    checklist = (ROOT.parents[2] / "tasks/todo.md").read_text().splitlines()
    decision = ("- **26** — Accept the [full-action development diagnostics]"
                f"(../civvis-rl/results/action_v2/{REF.name}/README.md).")
    require("- [x] 26 — Measure the full-action Env ceiling (C diagnostic panel and visibility evidence "
            "independently checked, timing excluded)" in checklist
            and decision in checklist, "Task 26 decision")
    ref = _inventory(REF, "95b027a8af5e302a2de33e6bed5b2e23f4c8e70e727e47c91a87f84e44915f6d")
    vis = _inventory(VIS, "ec672ae36ef07cd51fc3d88c4141046104cfde36bbcee077bdefbc8a73192b8e")
    manifest, verified, capabilities, before = (c.decode(ref[k + ".json"]) for k in
                                                ("manifest", "verified", "capabilities", "unresolved"))
    report, after = c.decode(vis["report.json"]), c.decode(vis["preflight.json"])
    inputs, runs = matrix["inputs_sha256"], manifest["source_records"]
    visibility_digest = sha256(vis["report.json"]).hexdigest()
    require(verified["files"]["capabilities.json"] == sha256(ref["capabilities.json"]).hexdigest()
            and after["visibility"]["report"] == inputs["visibility/report.json"] == visibility_digest
            and after["visibility"]["original"] == sha256(ref["unresolved.json"]).hexdigest(), "input digests")
    require(manifest["pin"] == capabilities["pin"] == matrix["pin"]
            and manifest["history_sha256"] == matrix["historical_sha256"]
            and manifest["split_sha256"] == inputs["split.json"]
            and {name: r["run_sha256"] for name, r in capabilities["variants"].items()}
            == {name: run for run, name in runs.items()}
            and all(inputs[f"reference/{run}/run.json"] == run for run in runs)
            and all(inputs["reference/" + k] == v for k, v in verified["files"].items())
            and report["pairs"] == inputs["reference/pairs.jsonl"]
            and report["events"] == inputs["reference/first.jsonl"]
            and all(runs[b["run_sha256"]] == b["variant"] for b in before["blockers"]), "reference inputs")

    early, later = _visibility(before["blockers"], report)
    joins, mechanisms = matrix["reference"], Counter()
    decisions = 0
    for variant, source in capabilities["variants"].items():
        for mode, cell in source["modes"].items():
            prefix = f"{variant}.{mode}."
            counts = Counter(totals(joins, prefix))
            require(counts.total() == cell["cases"] == 100
                    and counts["script_identity"] == cell["log_equal"] == (100 if variant == "E0" else 0)
                    and (variant != "E0" or cell["summary_equal"] == cell["cases"])
                    and sum(totals(early, prefix).values()) == cell.get("first_board_difference", 0),
                    f"reference coverage for {variant} {mode}")
            mechanisms.update(counts)
            decisions += cell["decisions"]
    original = Counter(before["mechanisms"])
    require(before["ready"] is False and original.pop("unknown_boundary") == early.total()
            and original + Counter(report["comparisons"]) == mechanisms == after["mechanisms"]
            and {k: n for k, n in joins.items() if ".deferred_visibility" in k} == early
            and after["visibility"]["later"] == later and after["ready"] is True
            and after["blockers"] == matrix["blockers"] == []
            and before["confirmation"] == report["confirmation"] == after["confirmation"] == "HOLD"
            and decisions == verified["totals"]["decisions"]
            and sum(joins.values()) == before["cases"] == after["cases"] == verified["totals"]["cases"] == 1800,
            "reference reconciliation")
    return dict(joins=sum(joins.values()), decisions=decisions, mechanisms=dict(mechanisms),
                visibility_sha256=visibility_digest, orders=sum(r["orders"] for r in report["results"]),
                batches=report["starts"], comparisons=early.total(), later=dict(later), timing="excluded")


def _coverage(counts):
    """Check published margins only. Per-request precedence needs the sealed chains."""
    kinds, primary = Counter(), Counter()
    for key, n in totals(counts, "kind.").items():
        kind, disposition = key.split(".")
        kinds[kind] += n
        primary[disposition] += n
    eligible = kinds["produce"] - counts.get("production.advanced", 0)
    applied = Counter(totals(counts, "applied_kind."))
    require(kinds == totals(counts, "requested.") and primary == totals(counts, "primary.")
            and primary.total() == counts["requested"] == counts["four_checks"] + primary["advanced"]
            and applied.total() == counts["exact_applied"]
            and applied + Counter(move_to=counts["expansion_arrivals"]) == totals(counts, "covered.")
            and counts["covered"] == applied.total() + counts["expansion_arrivals"]
            and all(sum(totals(counts, f"production.{axis}.").values()) == eligible
                    for axis in ("family", "real", "view", "primary", "cross")), "request and production margins")
    return {k: counts[k] for k in ("requested", "covered", "exact_applied", "effect", "requested.produce")}


def _residuals(rows):
    for row in rows:
        require(bool(row["first_invalidated_kind"]) == bool(row["first_invalidated_step"])
                and bool(row["later_actor"]) == bool(row["later_step"]), "incomplete consumer or later actor")
        if row["later_actor"]:
            require(int(row["later_step"]) > int(row["step"]) and row["later_actor"] != row["unit_id"]
                    and row["origin"] == "move" and not row["observed_owner"], "unmatched later actor")
    buys = [r for r in rows if r["origin"] == "buy"]
    require(all(r["city"] and r["first_invalidated_kind"]
                and int(r["producer"]) < int(r["first_invalidated_step"]) <= int(r["step"])
                for r in buys), "missing purchase or invalidated consumer")
    wrong, = [r for r in rows if r["primary"] == "id_collision"]
    require(wrong["origin"] == "buy" and wrong["observed_owner"] == wrong["planned_owner"] == wrong["seat"]
            and wrong["observed_unit"] and wrong["observed_unit"] != wrong["planned_unit"], "wrong birth")

    def actor(r):
        return {key: int(r[key]) for key in ("seed", "seat", "turn", "unit_id")}

    movements = [dict(actor(r), later_actor=int(r["later_actor"]) if r["later_actor"] else None)
                 for r in rows if r["origin"] == "move" and not r["observed_owner"]]
    retained = Counter(r["mode"] for r in buys if r["purchase_probe"])
    missing = Counter(r["mode"] for r in buys if not r["purchase_probe"])
    unknown = Counter(r["mode"] for r in rows if r["origin"] != "buy" and not r["first_invalidated_step"])
    return dict(standalone_purchase_probes=dict(retained), missing_purchase_probes=dict(missing),
                nonpurchase_without_recorded_consumer=dict(unknown), absent_move_origins=movements,
                collision=dict(actor(wrong), planned_unit=wrong["planned_unit"],
                               observed_unit=wrong["observed_unit"]))


def verify():
    """Recompute the compact findings without granting clearance or claiming recovery."""
    history = diagnosis_controls.verify()
    prior = _checked(PRIOR, "b01bc9d14135090086e5829c1bb0896ecd9d03935ba5f138666da2ded8f98b8f")
    require(c.same(history, c.decode(prior)["historical"]), "changed prior development review")
    files = _inventory(CLOSED, "162ba5882b04b4279f01ce52e59af852e2503bf0ba6af4181a6e7a67b888a726")
    run, matrix, summary = (c.decode(files[k + ".json"]) for k in ("run", "matrix", "summary"))
    # Compare winners, verdicts and capital histories case by case with the original reader.
    original = runpy.run_path(str(CLOSED / "verify.py"))
    require(original["summary"](files) == files["summary.json"], "closed development summary")
    # Restore sparse counters and the original report column order after sorted JSON.
    matrix["modes"] = {k: Counter(matrix["modes"][k]) for k in ("full", "fog")}
    require(c.report_text(matrix).encode() == files["report.md"], "closed development report")
    receipt = matrix["constructor_receipt"]
    inputs = dict(run["inputs_sha256"])
    binding = inputs.pop("causes-inputs.json")
    require(run["workers"] == 1 and run["build"] == matrix["build"]
            and run["inputs_sha256"] == matrix["inputs_sha256"] and len(inputs) == 17
            and sha256(c.compact(inputs, sort=True) + b"\n").hexdigest() == binding
            and receipt["run_sha256"] == matrix["run_sha256"] == history["run_sha256"]
            and receipt["starts"] == summary["starts"] == history["pairs"] * 3 == 600
            and receipt["ledger_sha256"] == summary["ledger_sha256"]
            and matrix["historical_blockers"] == [] and matrix["private_ai_attempts"] == "unknown",
            "closed run or receipt")
    cases = list(csv.DictReader(files["interventions.csv"].decode().splitlines()))
    switches = Counter(r["switch"] for r in cases)
    require(set(switches) == {"move_to", "government"}
            and all(int(r["first"]) < int(r["first_effect"]) and 4 <= int(r["chiefdom_turn"]) <= 7
                    and r["switch_step"] == r["first" if r["switch"] == "move_to" else "first_effect"]
                    for r in cases), "unexpected intervention")
    return dict(history, scope="published Task 27 development diagnosis", schema="task27.development/1",
                starts=receipt["starts"], pin=matrix["pin"], release=run["build"]["repo_commit"],
                chains_sha256=matrix["chains_sha256"], chains_source="published matrix digest only",
                prior_report_sha256=sha256(prior).hexdigest(), comparative_timing="excluded",
                matrix_sha256=sha256(files["matrix.json"]).hexdigest(),
                summary_sha256=sha256(files["summary.json"]).hexdigest(),
                strategic_causality=summary["strategic_causality"],
                private_ai_attempts=matrix["private_ai_attempts"],
                reference=_reference(matrix), coverage={k: _coverage(v) for k, v in matrix["modes"].items()},
                residuals=_residuals(list(csv.DictReader(files["melee.csv"].decode().splitlines()))),
                interventions=dict(switches, changed_summaries=sum(int(r["terminal_changed"]) for r in cases),
                                   changed_winners=sum(r["menu_winner"] != r["toggle_winner"] for r in cases)))
