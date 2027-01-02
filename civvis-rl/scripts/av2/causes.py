"""Task 27 offline evidence joins. No simulator calls.

First stage the reviewed controls/{pairs,witnesses}.jsonl and Task 26's
reference/{pairs.jsonl,first.jsonl,capabilities.json,<run>/run.json}.
Use --reference-check to diagnose blockers without writing a receipt.
Run with --bind before reserving the fresh causes panel. Then run without
--bind on its completed shards. --witness SEED SEAT MODE reprints one case
from verified evidence, including successful-prefix lengths and step joins.
Use --verify to check a closed report in place. Both reads support sealed archives.
"""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from . import reference, strike
from .controls import check_terminals
from .custody import BASE, Ledger, PIN
from .gates import _validate_arm
from .workers import WORKERS, worker_count

ROOT = Path(__file__).resolve().parents[2]
HISTORICAL_M_SHA = "e5fd489a7786e5d7a6b5061a247cb06567a3488c9a6a6cd9b14ffe09680a0747"
HISTORICAL_M = ROOT / "results/action_v2" / ("reconciliation-" + HISTORICAL_M_SHA[:12]) / "reconciliation.json"
PANEL = list(range(10000, 10050))
VARIANTS = ("E0", "E-exact", "E-expanded", "E+-exact", "E+-expanded",
            "F-exact", "F-expanded", "F+-exact", "F+-expanded")
PRIORITY = ("advanced", "missing", "wrong_owner", "id_collision", "missing_target",
            "wrong_target", "mandatory", "view_unavailable", "authority_unavailable", "unlisted",
            "family", "same_front", "repeat_city", "c10", "cap", "overflow", "ambiguous",
            "substituted", "declined", "refusal", "partial", "noop", "exact")
GAPS = ("unlisted", "c10_masked", "refusal", "advanced", "partial_move_to")
REFERENCE_EVENTS = set(GAPS) | {"first_log_difference", "notes_drift", "first_board_difference",
                                "terminal", "expansion_step", "capture_fallback", "synthetic_end",
                                "verified_order", "teacher_fallback"}
FEATURES = ["v2-lab", "civvis-domination/testing", "civvis-env/trace", "civvis/closed-experiments"]
# Digest of the sorted nine RunSpec IDs from the d9e6289 C calibration.
# Only the reviewed historical reference may have six workers.
PARALLEL_REFERENCE = "e83e2c26322930f7cd1d4f55122dfd29e52da4c42cab38b02d0b9441dd31de90"
# Frozen Rust designs commit the exact ordered vocabulary, profile, caps,
# controller settings and nine Task 26 variants, independent of build and run.
DESIGNS = {
    "E0": "68f2f903e3be9d75683a6e953897786e664798d304bcc308ed14a0c5074088d2",
    "E-exact": "df4b49f04fec24a5dc8fccf6a3014f9df3e72d5de3335d14648154831a447c85",
    "E-expanded": "1c608532d4665dce5ec6a280e9e894c2e0b1941f33d92360ee9ffd3a5ee829d6",
    "E+-exact": "f55f112475fd3014e7416632b8c230705c70e7dd6257de3e4822441dcf1ed7bf",
    "E+-expanded": "2b39e7dd6d6fe8016634c31f972035538bd892f39316c9fcc71780be23fa0c80",
    "F-exact": "cd69e55681972600946b3e605568a410a63dcd052265057604b45fd2040a5f3b",
    "F-expanded": "da571e78c997692db20562942ddbe716bf3589af165092fdc16d81b74c9b0143",
    "F+-exact": "21524e38ad03c020c89366b505a53fb0a232d549648974d0e326677235bc2fae",
    "F+-expanded": "f46301e35b9828ea91f6389c874fd79c50c580ed4c9ed37867bc9133b7def50b",
    "M": "9fca0d6e1c27dba72904f116435c1898a11eaf6c9651c3bb9517757e1284c0b0"
}
BINDING = "causes-inputs.json"
OUTPUTS = ("matrix.json", "chains.jsonl", "report.md")


def require(test, reason):
    if not test:
        raise ValueError(reason)


def compact(obj, *, sort=False):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=sort,
                      allow_nan=False).encode()


def same(a, b):
    return compact(a, sort=True) == compact(b, sort=True)


def digest(obj):
    return hashlib.sha256(compact(obj)).hexdigest()


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unique(items):
    items = list(items)
    obj = dict(items)
    require(len(obj) == len(items), "duplicate JSON key")
    return obj


def decode(data):
    obj = json.loads(data, object_pairs_hook=unique)
    compact(obj)  # also rejects NaN, Infinity and overflow to infinity
    return obj


def read(path):
    return decode(path.read_bytes())


def lines(path):
    with path.open("rb") as stream:
        for i, line in enumerate(stream, 1):
            require(line.endswith(b"\n"), f"partial line {i} in {path}")
            row = decode(line)
            require(isinstance(row, dict), f"invalid record {i} in {path}")
            yield row


def map_keys(seed, *, fog_only=False):
    for fog in ([True] if fog_only else [False, True]):
        for seat in (0, 1):
            yield dict(seed=seed, study="C", seat=seat, fog_honest=fog, opp="Basic",
                       free_cities="Basic", max_turns=250, replicate=0, opponent_seed_salt=0)


def keys(*, fog_only=False):
    for seed in PANEL:
        yield from map_keys(seed, fog_only=fog_only)


def mode(key):
    return "fog" if key["fog_honest"] else "full"


def case(key):
    return key["seed"], key["seat"], mode(key)


def check_keys(rows, expected):
    for row, key in zip(rows, expected, strict=True):
        require(same(row["key"], key), f"unexpected or duplicate case at {key}")


def uint(n):
    return type(n) is int and n >= 0


def check_events(key, arm, events, *, executor_report=False):
    # Audit::observe sees the terminal advance inside play_turn. Audit::report
    # records the completed teacher turn once play_turn returns. Only the
    # executor stream has that non-playing record after its terminal state.
    end = len(events) - (2 if executor_report else 1)
    require(end >= 0 and events[end]["status"] == "terminal", f"missing terminal {arm} {key}")
    if executor_report:
        last, report = events[end:]
        require(arm in ("L", "R", "V") and report["status"] == "teacher_turn"
                and report["index"] is report["action"] is report["end_cause"] is None
                and report["prefix_len"] == 0 and same(report["decision"], last["decision"])
                and same(report["before"], last["after"]) and same(report["after"], last["after"]),
                "detached executor report")
    for i, e in enumerate(events):
        require(same(e["key"], key) and e["arm"] == arm and e["schema"] == "av2.event/1"
                and uint(e["sequence"]) and e["sequence"] == i
                and uint(e["prefix_len"]) and uint(e["decision"]) and uint(e["order_offset"])
                and uint(e["turn"]) and e["turn"] > 0
                and (e["index"] is None or uint(e["index"]) and e["index"] < e["prefix_len"])
                and (e["status"] == "terminal") == (i == end),
                f"invalid event join {arm} {key} sequence {i}")


def fields(event, group="resources"):
    return unique((c["field"], (c["before"], c["after"])) for c in event[group])


def totals(counts, prefix):
    return {k[len(prefix):]: v for k, v in counts.items() if k.startswith(prefix)}


def coverage(row):
    cov, arm = row["coverage"], row["ttm_detail"]
    c = Counter(arm["counters"])
    for counts in (c, cov["requested"], cov["covered"], cov["produce"]):
        require(all(isinstance(k, str) and k and uint(n) for k, n in counts.items()), "invalid count")
    require(all(uint(cov[n]) for n in ("decisions", "turns", "move_to_progress", "capture_fallbacks"))
            and isinstance(cov["refusals"], list) and arm["replans"] == 0, "invalid L coverage")
    require(not Counter(cov["covered"]) - Counter(cov["requested"]), "coverage outside requests")
    require(sum(cov["produce"].values()) == cov["requested"].get("produce", 0), "production count")
    hist = arm["branching"]
    require(all(uint(k) and k and uint(n) and n for k, n in hist)
            and [k for k, _ in hist] == sorted(set(k for k, _ in hist))
            and sum(n for _, n in hist) == cov["decisions"], "branching histogram")
    require(c["requested"] == sum(cov["requested"].values())
            == c["exact_applied"] + c["refused_requests"] + c["skipped_exact"]
            and sum(cov["covered"].values()) == c["exact_applied"] + c["expansion_arrivals"],
            "inconsistent coverage")
    return c


def check_m(row):
    c = coverage(row)
    cov = row["coverage"]
    primary = totals(c, "primary.")
    by_kind, by_primary = Counter(), Counter()
    for name, count in totals(c, "kind.").items():
        kind, disposition = name.rsplit(".", 1)
        by_kind[kind] += count
        by_primary[disposition] += count
    require(primary.keys() <= set(PRIORITY) and by_primary == Counter(primary)
            and sum(primary.values()) == c["requested"] and by_kind == Counter(cov["requested"]),
            "one primary per request and kind required")
    require(all(n <= c["flag." + k] for k, n in primary.items())
            and c["four_checks"] + c["primary.advanced"] == c["requested"]
            and c["effect"] == c["flag.exact"] <= c["exact_applied"]
            and c["turns"] == cov["turns"]
            and sum(totals(c, "first_turn.").values()) <= cov["turns"]
            and sum(totals(c, "first_game.").values()) <= 1
            and sum(totals(c, "consequential_game.").values()) <= 1, "disposition flags")
    require(c["expansion_requests"] == by_kind["move_to"]
            and c["expansion_arrivals"] + c["partial_expansions"] == cov["move_to_progress"]
            and max(c["pre_advance_arrivals"], cov["move_to_progress"]) <= c["expansion_requests"]
            and c["pre_advance_arrivals"] <= cov["move_to_progress"]
            <= c["expansion_steps"] - c["expansion_refusals"]
            and c["refused_requests"] + c["expansion_refusals"] == len(cov["refusals"])
            and c["exact_applied"] + c["refused_requests"] + c["expansion_steps"]
            + c["synthetic_ends"] + c["capture_fallbacks"] == cov["decisions"]
            and c["capture_fallbacks"] == cov["capture_fallbacks"], "legacy decision totals")
    require(c["attack.missed"] == by_kind["attack"] - cov["covered"].get("attack", 0)
            and c["attack.missing"] + c["attack.wrong_owner"] == c["attack.unowned"] <= c["attack.missed"]
            and c["attack.absent_unowned"] <= min(c["attack.unowned"], c["attack.absent"])
            and c["attack.absent"] <= c["attack.missed"], "melee denominator")
    require(sum(totals(c, "attack.birth.").values()) == by_kind["attack"]
            and sum(totals(c, "attack.miss_birth.").values()) == c["attack.missed"]
            and all(n <= c["attack.birth." + origin] for origin, n in totals(c, "attack.miss_birth.").items()),
            "missing attack producers")
    # Read historical engineering fixtures for diagnosis only. A live
    # campaign must also bind v2 in run_spec() and in each outcome.
    if "attribution_diagnostics" in c:
        applied = Counter(totals(c, "applied_kind."))
        refused = Counter(totals(c, "refused_kind."))
        require(c["attribution_diagnostics"] == 2 and applied.total() == c["exact_applied"]
                and refused.total() == c["refused_requests"] and not (applied + refused - by_kind)
                and applied + Counter(move_to=c["expansion_arrivals"]) == Counter(cov["covered"])
                and not (applied["move_to"] or refused["move_to"]), "kind coverage")
        require(c["attack.historical_missing"] + c["attack.overflow_unowned"] == c["attack.absent_unowned"]
                and all(c["attack."+name] == c["kind.attack."+name]
                        for name in ("advanced", "missing", "wrong_owner"))
                and c["attack.unowned"] - c["attack.absent_unowned"] <= refused["attack"]
                and c["attack.cutoff_unowned"] <= c["attack.advanced"] <= c["attack.absent"]
                and c["attack.advanced"] + c["attack.absent_unowned"] <= c["attack.absent"]
                and c["attack.absent"] + refused["attack"] == c["attack.missed"]
                and c["attack.refusal"] == refused["attack"]
                and c["attack.overflow_unowned"] <= c["flag.overflow"], "historical attack precedence")
    for axis in ("family", "real", "view", "changes", "primary", "cross"):
        require(sum(totals(c, f"production.{axis}.").values()) + c["production.advanced"]
                == by_kind["produce"], f"production {axis}")
    margins = {axis: Counter() for axis in ("family", "real", "view", "primary")}
    for cell, n in totals(c, "production.cross.").items():
        for axis, label in zip(margins, cell.split("."), strict=True):
            margins[axis][label] += n
    for axis, projected in margins.items():
        require(projected == Counter(totals(c, f"production.{axis}.")), f"inconsistent production {axis}")
    audited = by_kind["produce"] - c["production.advanced"]
    require(all(n <= audited for key, n in totals(c, "production.").items()
                if "." not in key and key != "advanced")
            and c["production.same_front_effect"] <= c["production.same_front"]
            and c["production.advanced"] == c["kind.produce.advanced"], "production subset")
    return c


def stable(a, b):
    return all(a[k] == b[k] for k in ("game", "log", "log_len", "fog_memory", "without_notes"))


def break_witness(row, events):
    """Only a gap at the final shared prefix can witness the first log break."""
    c = Counter(row["ttm_detail"]["counters"])
    boundary = next((e for e in events if e["status"] == "first_board_difference"), None)
    if boundary:
        return boundary
    if c["log_equal"]:
        return next((e for e in events if e["status"] == "notes_drift"), None)
    mismatch = next((e for e in events if e["status"] == "first_log_difference"), None)
    for event in events:
        if event is mismatch:
            break
        if event["status"] in GAPS:
            prior, pending = fields(event)["prefix"]
            if prior["aligned"] < c["aligned_orders"] and prior["aligned"] == pending["log_len"]:
                continue
            if mismatch and not same(fields(mismatch)["log_entry"][0], prior["next"]):
                return mismatch
            return event
    return mismatch


def reference_break(row, events):
    """Classify the earliest supported mechanism, never infer an AI refusal.

    A downstream board difference with *no* locally verified first break
    remains blocking even if summaries coincide.
    """
    c = Counter(row["ttm_detail"]["counters"])
    a, b = fields(events[-1])["state"]
    seen = {e["status"] for e in events}
    if seen - REFERENCE_EVENTS or "first_board_difference" in seen:
        return "unknown_boundary", True
    if row["variant"] == "E0":
        return ("script_identity", False) if a == b and c["log_equal"] and c["summary_equal"] else ("script_drift", True)
    e = break_witness(row, events)
    if e is not None and not c["log_equal"]:
        status = e["status"]
        if status == "first_log_difference":
            return "unknown_success_prefix", True
        data = fields(e)
        prefix, pending = data["prefix"]
        if not (prefix["aligned"] == pending["log_len"] == c["aligned_orders"]
                and same(prefix["next"], [row["key"]["seat"], e["action"]])):
            return "unknown_post_treatment", True
        checks = data["clone_apply"][1]
        real, view = checks["real"], checks["view"]
        if status == "unlisted":
            supplier = view if row["variant"].startswith("F") else real
            rank = "plus_rank" if "+" in row["variant"] else "raw_rank"
            if supplier[rank] is not None or real["error"] is not None:
                return "unknown_omission", True
            if view["error"] is not None and supplier is view:
                return "view_unavailable", False
            if real["movement"] and not real["movement"]["arrived"]:
                return "unlisted_partial_path", False
            return "executable_unlisted", False
        if status == "refusal" and real["error"] is not None and view["error"] is None:
            return "view_only_hypothesis", False
        if status == "partial_move_to" and real["movement"] and not real["movement"]["arrived"]:
            return "partial_path", False
        return "unknown_" + status, True
    if c["summary_equal"] and c["log_equal"] and stable(a, b):
        if a["notes"] != b["notes"] or "notes_drift" in seen:
            return "notes_only", False
        if a == b:
            return "identical", False
    return "unknown_terminal", True


def validate_state(s):
    require(set(s) == {"game", "log", "log_len", "visible", "notes", "without_notes", "fog_memory"}
            and uint(s["log_len"]) and all(re.fullmatch("fnv1a64:[a-f0-9]{16}", s[n]) for n in ("game", "log"))
            and all(re.fullmatch("[a-f0-9]{64}", s[n]) for n in ("visible", "notes", "without_notes", "fog_memory")),
            "invalid board fingerprint")


def common(row, events, run, spec):
    v, key = row["variant"], row["key"]
    d = spec["design"]
    base, arm = row["native_detail"], row["ttm_detail"]
    require(row["schema"] == "av2.outcome/1" and row["run_sha256"] == run
            and v == d["variant"] and row["executor"] == d["executor"]
            and [base["id"], arm["id"]] == d["arms"], "outcome does not belong to run")
    for label in ("native", "ttm"):
        summary = row[label]
        _validate_arm(summary, key["seat"], key["max_turns"], label)
        detail = row[label + "_detail"]
        ended = False
        for h, snap in zip((25, 50, 100, 150, 250), detail["snapshots"], strict=True):
            require(snap["horizon"] == h and (not ended or snap["terminal"] and not snap["at_risk"])
                    and (snap["terminal"] or snap["at_risk"])
                    and (not snap["at_risk"] or h <= summary["turn"]), "invalid snapshot boundary")
            if snap["terminal"]:
                require(all(same(snap[f], summary[f]) for f in ("score", "power", "cities"))
                        and all(same(snap[f], detail[f]) for f in ("alive", "growth", "spend")),
                        "terminal state not carried")
            ended = snap["terminal"]
    check_events(key, v, events)
    for e in events:
        left, right = fields(e)["state"]
        for label, s in (("before", left), ("after", right)):
            validate_state(s)
            require(e[label] == {k:s[k] for k in ("game", "log", "visible")}, "detached state")
        require(e["decision"] <= row["coverage"]["decisions"], "event outside decisions")
    terminal = events[-1]
    left, right = fields(terminal)["state"]
    require(terminal["error"] is None and terminal["turn"] == row["ttm"]["turn"]
            and terminal["seat"] == key["seat"] and terminal["end_cause"] == arm["end_cause"]
            and terminal["decision"] == row["coverage"]["decisions"]
            and left["log_len"] == base["counters"]["successful_orders"]
            and right["log_len"] == arm["counters"]["successful_orders"]
            and same(fields(terminal)["summary"], [row["native"], row["ttm"]])
            and fields(terminal, "captures")["military_provenance"] ==
            (base["military_provenance"], arm["military_provenance"]), "terminal join")
    return left


def inspect_reference(row, events, cell, *, legacy=True):
    reference.check_case(row, events, legacy=legacy)
    c = coverage(row)
    cov, v, arm = row["coverage"], row["variant"], row["ttm_detail"]
    require(not arm["overflows"] and not arm["caps"]
            and c["refusal"] == len(cov["refusals"])
            and c["summary_equal"] == int(same(row["native"], row["ttm"]))
            and c["unlisted"] == c["unlisted_executable"] + c["unlisted_short"] + c["unlisted_refused"],
            "reference accounting")
    base_len = row["native_detail"]["counters"]["successful_orders"]
    total = c["successful_orders"]
    prefix = c["aligned_orders"]
    require(prefix <= min(total, base_len) and c["log_equal"] == int(prefix == total == base_len)
            and fields(events[-1])["common_prefix"][1] == prefix, "successful-order prefix")
    if v == "E0":
        require(c["summary_equal"] == c["log_equal"] == 1 and not c["skipped_exact"] and not c["refusal"]
                and c["verified_orders"] == c["exact_applied"] + c["teacher_fallbacks"]
                and c["sentinels"] == cov["turns"] and c["requested"] == row["native_detail"]["counters"]["replay_applied"],
                "E0 identity failed")
    if not v.endswith("-expanded"):
        require(c["expansion_requests"] == c["expansion_steps"] == c["expansion_arrivals"] == 0,
                "exact reference substituted a move")
    statuses = Counter(e["status"] for e in events)
    require(bool(statuses["first_log_difference"]) == (prefix < total), "missing or false first log break")
    for reason in (*GAPS, "notes_drift", "first_board_difference"):
        require(bool(statuses[reason]) == bool(c[reason]), f"missing or false {reason} witness")
    require(bool(statuses["expansion_step"]) == bool(c["expansion_steps"]), "expansion witness")
    for e in events:
        status = e["status"]
        data = fields(e)
        require(status not in ("mismatch", "mutable_refusal"), "failed reference")
        if status == "first_log_difference":
            require(statuses[status] == 1 and data["common_prefix"] == (prefix, prefix)
                    and data["log_entry"][0] != data["log_entry"][1]
                    and same(data["log_entry"][1], [e["seat"], e["action"]]),
                    "wrong first log divergence")
        if status not in GAPS:
            continue
        prior, pending = data["prefix"]
        probes = data["clone_apply"][1]
        require(set(probes) == {"real", "view"} and prior["aligned"] <= pending["log_len"]
                and pending["log_len"] == data["state"][0]["log_len"]
                and probes["real"]["before"] == data["state"][0]
                and probes["real"]["after"] == data["state"][1]
                and e["action"] is not None, "detached reference probes")
        for role, p in probes.items():
            validate_state(p["before"])
            validate_state(p["after"])
            require(p["error"] is None or p["before"] == p["after"], "mutable refusal")
            if status == "unlisted":
                cell[f"first_unlisted_{role}_apply_ok"] += int(p["error"] is None)
    cell.update(c)
    cell.update(cases=1, events=len(events), decisions=cov["decisions"], teacher_turns=cov["turns"],
                fallbacks_capture=cov["capture_fallbacks"], first_unlisted_witnesses=statuses["unlisted"])
    for name in ("requested", "covered"):
        cell.update({name+"."+kind:n for kind, n in cov[name].items()})
    return reference_break(row, events)


def reference_version(specs):
    releases = {(s["build_sha256"], s["protocol_sha256"], s["workers"],
                 s["design"]["settings"].get("reference_diagnostics", 1)) for s in specs.values()}
    require(len(specs) == len(VARIANTS) and len(releases) == 1, "mixed Task 26 releases")
    _, _, workers, version = releases.pop()
    require(workers == 1 or (workers == 6 and version == 1 and digest(sorted(specs)) == PARALLEL_REFERENCE),
            "unreviewed parallel reference panel")
    return version


def run_spec(path, run, variant, split, *, inputs=None, protocol=None):
    require(re.fullmatch("[a-f0-9]{64}", run) and sha(path) == run, "RunSpec digest")
    spec = read(path)
    build, d = spec["build"], spec["design"]
    # Verify the original design with only the documented format marker
    # removed. The run and executor digests below still use the exact bytes.
    settings = dict(d["settings"])
    if variant == "M":
        require(same(settings.pop("attribution_diagnostics", None), 2), "unknown M diagnostics")
    elif "reference_diagnostics" in settings:
        require(same(settings.pop("reference_diagnostics"), 2), "unknown reference diagnostics")
    require(digest(dict(d, settings=settings)) == DESIGNS[variant], "unregistered design")
    workers = spec["workers"]
    require(spec["schema"] == "av2.run/1" and type(workers) is int
            and workers in (WORKERS if variant == "M" else (1, 6)) and spec["seeds"] == PANEL
            and spec["command"] == ("causes" if variant == "M" else "reference")
            and spec["split_sha256"] == split and spec["inputs_sha256"] == (inputs or {})
            and (protocol is None or spec["protocol_sha256"] == protocol)
            and re.fullmatch("[a-f0-9]{64}", spec["protocol_sha256"])
            and digest(spec) == run and spec["build_sha256"] == digest(build)
            and spec["design_sha256"] == digest(d)
            and spec["seed_plan_sha256"] == digest([PANEL, "C", [False, True], d["config"]])
            and spec["executor_sha256"] == digest([build["repo_commit"], d["executor"], d["settings"]]),
            "wrong, stale or mixed run")
    require(build["clean"] is True and build["submodule_clean"] is True and build["civvis_commit"] == PIN
            and build["features"] == FEATURES and re.fullmatch("[0-9a-f]{40}", build["repo_commit"])
            and all(re.fullmatch("[0-9a-f]{64}", build[k]) for k in ("binary_sha256", "cargo_lock_sha256",
                    "civvis_lock_sha256", "scripts_config_sha256")) and build["rules_fingerprint"]
            and build["platform"] and build["rustc"], "unclean or unpinned provenance")
    require(d["variant"] == variant and d["settings"]["starts"] == (
        ["N", "M", "M-toggle"] if variant == "M" else d["arms"]), "unexpected constructor schedule")
    if variant == "M":
        require(d["settings"]["primary"] == list(PRIORITY), "wire priority differs from the reader")
    return spec


def groups(stream, rows):
    """Consume contiguous event runs in outcome order, preserving both arms for controls."""
    tail = next(stream, None)
    for row in rows:
        group = []
        while tail is not None and same(tail["key"], row["key"]):
            group.append(tail)
            tail = next(stream, None)
        require(group, f"missing events for {row['key']}")
        yield row, group
    require(tail is None, "trailing events")


def history():
    manifest = read(ROOT / "results/action_v2/controls-34e139886c4f/manifest.json")
    path = ROOT / "results/ttm_basic_t250.jsonl"
    require(sha(path) == manifest["controls"]["comparison"]["historical_sha256"]
            and manifest["base"] == BASE and manifest["pin"] == PIN, "frozen Task 16 evidence changed")
    result = {}
    for row, key in zip(lines(path), keys(), strict=True):
        require(all(same(row[k], key[k]) for k in ("seed", "seat", "opp", "fog_honest", "replicate", "max_turns"))
                and row["civvis_commit"] == PIN and row["contract"] == "civvis-rl/2", "historical key")
        result[case(key)] = row
    return manifest, result


def controls(root, binding, manifest, frozen):
    for name in ("pairs", "witnesses"):
        field = f"controls/{name}.jsonl"
        binding[field] = sha(root / field)
        require(binding[field] == manifest[name + "_sha256"], f"wrong reviewed Task 25 {name}")
    rows = list(lines(root / "controls/pairs.jsonl"))
    check_keys(rows, keys(fog_only=True))
    result = {}
    for row, events in groups(lines(root / "controls/witnesses.jsonl"), rows):
        k = case(row["key"])
        require(row["run_sha256"] == manifest["run_sha256"] and row["variant"] == "controls"
                and row["executor"] == "U" and same(row["native"], frozen[k]["native"]),
                "Task 25 baseline mismatch")
        check_terminals(row, events)
        terminals = {}
        for arm in ("N", "U"):
            own = [e for e in events if e["arm"] == arm]
            require([e["sequence"] for e in own] == list(range(len(own))), "control order")
            terminals[arm] = next(e for e in own if e["status"] == "full_log_replay")["before"]
        result[k] = terminals
    return result


def _read_evidence(root):
    ledger = Ledger(root)
    ledger.reconcile()
    manifest, frozen = history()
    binding = {name:sha(root / name) for name in (
        "split.json", "protocol.json", "reference/pairs.jsonl", "reference/first.jsonl",
        "reference/capabilities.json")}
    protocol = read(root / "protocol.json")
    require((root / "protocol.sha256").read_text().split() == [binding["protocol.json"], "protocol.json"],
            "changed protocol")
    require(protocol["pin"] == PIN and protocol["base"] == BASE and protocol["schema"] == "av2.protocol/1"
            and binding["split.json"] == manifest["split_sha256"]
            and read(root / "split.json")["confirmation"]["state"] == "HOLD", "campaign identity")
    sources = controls(root, binding, manifest, frozen)
    # Reader-only cross-check before binding or printing a schedule. This file
    # never enters the Rust inputs and is never supplied to a teacher.
    for slot, item in historical_m().items():
        require(all(sources[slot]["U"][k] == v for k,v in item["U"].items()),
                f"historical U terminal differs at {slot}")
    caps = read(root / "reference/capabilities.json")
    require(caps["schema"] == "task26.reference-capabilities/1" and caps["pin"] == PIN
            and caps["constructors"] == 3600 and set(caps["variants"]) == set(VARIANTS)
            and caps["sha256"] == {n:binding["reference/"+n] for n in ("pairs.jsonl", "first.jsonl")},
            "incomplete Task 26 projection")
    specs = {}
    for variant in VARIANTS:
        cell = caps["variants"][variant]
        run = cell["run_sha256"]
        name = f"reference/{run}/run.json"
        spec = run_spec(root / name, run, variant, binding["split.json"])
        require(all(same(cell[k], spec["design"][k]) for k in ("arms", "settings", "executor"))
                and spec["build"]["rules_fingerprint"] == protocol["initializer"]["rules_fingerprint"],
                "capability manifest mismatch")
        binding[name] = run
        specs[run] = spec
    version = reference_version(specs)
    pairs = list(lines(root / "reference/pairs.jsonl"))
    check_keys(pairs, list(keys()) * len(specs))
    joined = groups(lines(root / "reference/first.jsonl"), pairs)
    records = defaultdict(dict)
    endpoints = defaultdict(dict)
    for run, spec in sorted(specs.items()):
        variant = spec["design"]["variant"]
        totals_by_mode = {"fog":Counter(), "full":Counter()}
        for key in keys():
            row, events = next(joined)
            k = case(key)
            state = common(row, events, run, spec)
            require(same(row["native"], frozen[k]["native"]), f"reference baseline drift {k}")
            arm = row["native_detail"]["id"]
            if k in sources:
                require(events[-1]["before"] == sources[k][arm], f"detached {arm} control {k}")
            require(state == endpoints[k].setdefault(arm, state), f"unstable {arm} source {k}")
            mechanism, blocking = inspect_reference(row, events, totals_by_mode[mode(key)], legacy=version == 1)
            first = break_witness(row, events)
            if first is None and blocking:
                first = events[-1]
            records[k][variant] = dict(run_sha256=run, mechanism=mechanism, blocking=blocking,
                                       aligned_orders=row["ttm_detail"]["counters"]["aligned_orders"],
                                       summary_equal=same(row["native"], row["ttm"]),
                                       log_equal=bool(row["ttm_detail"]["counters"]["log_equal"]),
                                       first=location(first), terminal_sequence=events[-1]["sequence"],
                                       first_gap=location(next((e for e in events if e["status"] in GAPS), None)),
                                       first_log=location(next((e for e in events if e["status"] == "first_log_difference"), None)),
                                       verdict=row["ttm"]["verdict"])
        require(same(totals_by_mode, caps["variants"][variant]["modes"]), "Task 26 mode totals differ")
    require(next(joined, None) is None, "extra reference cases")
    for k, arms in endpoints.items():
        check_control_identity(records[k]["E0"], arms)
    if (root / "visibility").exists() or (root / "visibility").is_symlink():
        from . import boundary
        boundary.attach(root, binding, records, specs)
    return binding, frozen, records, endpoints


def check_control_identity(script, arms):
    if not stable(arms["N"], arms["U"]):
        # N vs U is upstream of U vs E0. Preserve both discrepancies if
        # present, even when the scripted arm has no differing order.
        first = dict(status="control_terminal", N=arms["N"], U=arms["U"],
                     script=script["mechanism"], script_first=script["first"])
        script.update(blocking=True, mechanism="N_U_drift", first=first)


def reference_check(records):
    """Preflight exactly the reference failures that would invalidate the run."""
    panel = list(keys())
    require(set(records) == {case(key) for key in panel}, "incomplete reference cases")
    blockers = []
    counts = Counter()
    later = Counter()
    for key in panel:
        variants = records[case(key)]
        require(set(variants) == set(VARIANTS), "incomplete reference variants")
        for variant in VARIANTS:
            item = variants[variant]
            reason = item["mechanism"]
            counts[reason] += 1
            if "visibility" in item:
                later[item["visibility"]["later"]["mechanism"]] += 1
            if item["blocking"] is not False or (variant == "E0" and reason != "script_identity"):
                blockers.append(dict(key=key, variant=variant, reason=reason,
                                     run_sha256=item["run_sha256"], first=item["first"]))
    result = dict(schema="task27.reference-check/1", cases=sum(counts.values()), mechanisms=counts,
                  ready=not blockers, blockers=blockers, confirmation="HOLD")
    if later:
        from . import boundary
        result["visibility"] = dict(original=boundary.ORIGINAL, report=boundary.REPORT, later=later)
    return result


def evidence(root):
    """Used by binding, schedule export and the coordinator's pre-reservation check."""
    result = _read_evidence(root)
    failed = reference_check(result[2])["blockers"]
    if failed:
        first = failed[0]
        raise ValueError(f"{len(failed)} blocked reference cases, first {case(first['key'])} "
                         f"{first['variant']} {first['reason']}. Inspect --reference-check before reserving.")
    return result


def location(e):
    if e is None:
        return None
    result = {k:e[k] for k in ("arm", "sequence", "turn", "seat", "decision", "plan", "order_offset", "action", "status")}
    if e["source"] == "ai_log" and e["status"] in ("first_log_difference", "native_first_log"):
        # The frozen Task 26 writer always emitted zero here. The common
        # prefix identifies an individual entry, but not its isolated effect.
        result["state_scope"] = "ai_batch"
        if e["status"] == "first_log_difference":
            result["order_offset"] = reference.ai_log_offset(e)
        else:
            data = fields(e)
            a, b = data["state"]
            aligned = data["aligned"][0]
            require(a["log_len"] <= aligned < b["log_len"]
                    and e["order_offset"] == aligned - a["log_len"], "invalid native AI log offset")
    return result


def request_join(e, r, data, decisions):
    """Join sampled witnesses by chronological step, including unsampled producers."""
    step = r["step"]
    links = [v for v in r["links"].values() if v is not None]
    require(all(uint(v["step"]) and 0 < v["step"] < step for v in links)
            and all(v is None or uint(v) and 0 < v < step for v in (r["prior"], r["local"]))
            and (r["prior_auto"] is None or 0 < r["prior_auto"]["step"] < step), "forward producer")
    parent = e["parent"]
    require((not links and parent is None) or any(v["step"] == parent for v in links), "unlinked producer")
    previous = step
    for i, source in enumerate(r["ancestors"]):
        require(source["step"] == parent and 0 < parent < previous
                and (i > 0 or source in links), "out-of-order ancestry")
        previous, parent = parent, source.get("parent")
    require(parent is None and previous == r["root"]["step"], "detached root")
    chosen, flags = r["choices"], set(r["flags"])
    error = chosen[-1][2] if chosen else None
    expansion = "expansion" in flags
    require(e["action"]["type"] == r["kind"]
            and e["origin"] == ("observed" if chosen else "reconstructed")
            and e["source"] == ("learner_attempt" if chosen else "proposal")
            and same(e["error"], error) and same(e["refused"], error is not None if chosen else None)
            and ("refusal" in flags) == (error is not None)
            and ("declined" in flags) == (not chosen)
            and (r["kind"] == "move_to" and bool(chosen)) == expansion
            and (expansion or (len(chosen) <= 1 and same(r["legacy_covered"], bool(chosen) and error is None)))
            and (not chosen or expansion or e["index"] == e["full_rank"]), "detached request origin or outcome")
    require((e["index"] is None) == (not r["choices"])
            and len(r["choices"]) == len(r["decisions"])
            and (not r["choices"] or r["choices"][0][0] == e["index"])
            and ("advanced" in r["flags"]) == (e["prefix_len"] == 0), "unobserved learner selection")
    last = step - 1
    for i, ((idx, action, error), (s, decision, count)) in enumerate(zip(r["choices"], r["decisions"], strict=True)):
        require(all(uint(n) for n in (idx, count, s, decision))
                and idx < count <= 512 and last < s and decision == e["decision"] + i < decisions
                and (i or (s == step and count == e["prefix_len"]))
                and (error is None or isinstance(error, str) and error and i == len(chosen)-1)
                and (action["type"] == "move" and action["unit"] == e["action"]["unit"]
                     if expansion else same(action, e["action"])), "unbound expansion decision")
        last = s
    if "advanced" in flags:
        require(not chosen and "clone_apply" not in data, "tail reclassified as observed")
        return
    probes = data.get("clone_apply", (None, {}))[1]
    require(set(probes) == {"real", "view"} and re.fullmatch("[0-9a-f]{64}", r["tensor_sha256"]),
            "missing offline checks")
    for side, p in probes.items():
        unavailable = "authority_unavailable" if side == "real" else "view_unavailable"
        require(set(p) == {"error", "rank", "movement"} and (p["rank"] is None or uint(p["rank"]))
                and (p["error"] is None or isinstance(p["error"], str) and p["error"])
                and (p["error"] is not None) == (unavailable in flags)
                and (p["error"] is None and p["rank"] is None) == (side+"_unlisted" in flags),
                "unbound clone probe")
        m = p["movement"]
        if r["kind"] in ("move", "move_to"):
            require(isinstance(m, dict) and set(m) == {"from", "to", "moved", "advanced", "arrived"}
                    and all(type(m[k]) is bool for k in ("moved", "advanced", "arrived"))
                    and m["arrived"] == same(m["to"], e["action"]["to"])
                    and m["moved"] == (None not in (m["from"],m["to"]) and m["from"] != m["to"])
                    and (not m["advanced"] or m["moved"]), "invalid clone movement")
        else:
            require(m is None, "unexpected clone movement")
    if chosen and not expansion:
        require(same(probes["real"]["error"], e["error"]), "clone disagrees with refusal")


def survival(e, r, data, current):
    """Recompute the effect predicate from the paired immediate boundaries."""
    flags = set(r["flags"])
    difference = not r["legacy_covered"] or bool({"expansion", "partial", "id_collision"} & flags)
    known = difference and r["aligned_prefix"] and r["reconstructed"]
    require(all(type(r[k]) is bool for k in ("aligned_prefix", "reconstructed", "legacy_covered",
                                             "first", "turn_first", "consequential"))
            and known == ("survival" in data) == ("projected_vs_actual" in data)
            and ("unknown_consequence" in flags) == (difference and not known),
            "unsupported comparison boundary")
    if not known:
        require("reachable" not in data, "options without matched projection")
        return difference, False
    s = data["survival"][1]
    left, right = data["projected_vs_actual"]
    for value in (left, right):
        validate_state(value)
    require(all(type(s.get(k)) is bool for k in ("material", "options", "termination", "consequential")),
            "invalid survival evidence")
    if current:
        cutoff = s["automatic_end"]
        prior = r["prior_auto"]
        require(("advanced" in flags) == (cutoff is not None) and
                (same(right, data["state"][1]) if cutoff is None else
                 uint(cutoff) and prior and cutoff == prior["step"] and prior["turn"] == e["turn"]
                 and prior["action"] == {"type":"end_turn"} and prior["error"] is None),
                "disconnected automatic end")
        options = cutoff is None and not s["termination"] and r["kind"] != "end_turn"
        require(options == ("reachable" in data), "missing or detached menu comparison")
        if options:
            for view in data["reachable"]:
                require(set(view) == {"count", "prefix", "orders_left"} and uint(view["count"])
                        and view["count"] <= 512 and uint(view["orders_left"]) and view["orders_left"] <= 64
                        and re.fullmatch("[a-f0-9]{64}", view["prefix"]), "unbound option digest")
        require(s["options"] == (options and not same(*data["reachable"])), "wrong reachable options")
    consequence = s["material"] or s["options"] or s["termination"] or left["fog_memory"] != right["fog_memory"]
    require(consequence == s["consequential"], "unsupported consequential divergence")
    return difference, consequence


def historical_melee_miss(e, r, flags, actor):
    """Return Task 24's miss reason or None for a successful menu selection."""
    size, rank = e.get("prefix_len"), e.get("full_rank")
    require(uint(size) and size <= 512 and "full_rank" in e and (rank is None or uint(rank)),
            "missing or invalid melee menu observation")
    offered = rank is not None and rank < size
    past_k = rank is not None and not offered
    require(("advanced" in flags) == (size == 0) and ("overflow" in flags) == past_k
            and (not past_k or size == 512) and offered == bool(r["choices"])
            and same(e["index"], rank if offered else None)
            and same(e["refused"], e["error"] is not None if offered else None)
            and ("refusal" in flags) == (e["refused"] is True)
            and r["legacy_covered"] is (offered and not e["refused"]), "inconsistent melee disposition")
    if offered:
        return "refused" if e["refused"] else None
    if size == 0:
        return "ended"
    if past_k:
        return "past_k"
    if actor is None or actor["owner"] != e["seat"]:
        return "unit_missing"
    moves = actor.get("moves_left")
    require(type(moves) in (int, float) and math.isfinite(moves), "missing melee movement evidence")
    return "no_moves" if moves <= 0 else "other"


def melee_witness(e, r, flags, sampled):
    """Account for the actor at the request boundary, including unplayed tails."""
    require(isinstance(e.get("units"), list)
            and all(isinstance(d, dict) and {"field", "before", "after"} <= d.keys() for d in e["units"]),
            "incomplete melee observations")
    evidence = fields(e, "units")
    require({"actor", "birth", "birth_source"} <= evidence.keys(), "missing melee identities")
    actor = evidence["actor"][0]
    require(uint(e["seat"]) and uint(e["action"].get("unit")) and (actor is None or
            isinstance(actor, dict) and uint(actor.get("owner")) and same(actor.get("id"), e["action"]["unit"])),
            "wrong melee actor")
    reason = historical_melee_miss(e, r, flags, actor)
    advanced = "advanced" in flags
    missing = actor is None
    rival = not missing and actor["owner"] != e["seat"]
    require(("missing" in flags) == (missing and not advanced)
            and ("wrong_owner" in flags) == (rival and not advanced)
            and ("cutoff_unowned" in flags) == (advanced and (missing or rival)),
            "wrong melee ownership boundary")
    if reason is None:
        require(not (missing or rival), "covered melee without an owned actor")
    else:
        require(same(actor, evidence["actor"][1]), "missed melee changed the actor")
    planned, live = evidence["birth"]
    require(live is None or not (advanced or missing), "live melee birth without a current actor")
    # A failed reconstruction can lose the prefix on this very request.
    # Only require a collision for differing births when entry was known.
    collision = not (advanced or missing) and not same(planned, live)
    if not collision or r["reconstructed"] or r["aligned_prefix"] or r["links"]:
        require(("id_collision" in flags) == collision, "inconsistent melee identity collision")
    for birth, source in zip((planned, live), evidence["birth_source"], strict=True):
        require((birth is None) == (source is None) and (birth is None or
                uint(birth["step"]) and 0 < birth["step"] < r["step"]
                and same(source["step"], birth["step"])), "unbound melee birth")
    producer = evidence["birth_source"][0]
    origin = ("unknown" if missing and not advanced or not r["reconstructed"] else "initial")
    if producer is not None:
        origin = producer.get("kind", producer.get("source"))
        require(isinstance(origin, str) and origin and
                ("kind" not in producer or producer["action"]["type"] == origin), "wrong melee source")
    sampled["attack.birth."+origin] += 1
    if reason is not None:
        absent = reason != "refused"
        unowned = not advanced and (missing or rival)
        sampled["attack.miss_birth."+origin] += 1
        sampled["attack.missed"] += 1
        sampled["attack.absent"] += int(absent)
        sampled["attack.unowned"] += int(unowned)
        sampled["attack.absent_unowned"] += int(absent and unowned)
        sampled["attack.overflow_unowned"] += int(unowned and reason == "past_k")
        sampled["attack.historical_missing"] += int(reason == "unit_missing")
        for name in ("missing", "wrong_owner", "id_collision", "advanced", "post_treatment",
                     "refusal", "cutoff_unowned"):
            sampled["attack."+name] += int(name in flags)
    return evidence["birth_source"], reason


STRIKES = strike.DIRECT | strike.BOMBARD | {"priority_target", "theological_attack"}


def check_strike(e, request):
    """Bind both target inventories to the requested hex at the immediate order boundary."""
    action = e["action"]
    pos = action.get("target")
    require(action.get("type") == request["kind"] and request["kind"] in STRIKES
            and strike.position(pos) and uint(e.get("seat")), "invalid strike target")
    require(isinstance(e.get("captures"), list) and all(
        isinstance(item, dict) and set(item) == {"field", "before", "after"}
        and isinstance(item["field"], str) for item in e["captures"]), "missing strike inventories")
    records = fields(e, "captures")
    expected = {"target", "projected_target"} if request["reconstructed"] else {"target"}
    require(set(records) == expected, "wrong observed or projected strike inventories")
    for pair in records.values():
        for snapshot in pair:
            strike.check_snapshot(snapshot, action, e["seat"])
    strike.check_claims(records, request, e["seat"])
    return records


PARTNERS = {"link_units": "with", "combine_units": "with", "swap": "other", "condemn_heretic": "target_unit"}


def partner_witness(e, r, flags):
    """Match both pre-action partner lifetimes to the requested tuple."""
    action = e["action"]
    partner = action.get(PARTNERS[r["kind"]])
    require(uint(partner) and uint(action.get("unit")) and uint(e["seat"])
            and action["type"] == r["kind"], "incorrect partner operand")
    evidence = fields(e, "units")
    require("partner_inputs" in evidence, "missing partner evidence")
    planned, observed = evidence["partner_inputs"]
    advanced = "advanced" in flags
    require(isinstance(observed, dict) and (planned is not None or
            not r["reconstructed"] and not r["aligned_prefix"] and not r["links"]),
            "missing partner projection")
    sources = []
    for side in (planned, observed):
        if side is None:
            continue
        require(isinstance(side, dict) and set(side) == {"id", "owner", "birth", "source"}
                and same(side["id"], partner) and (side["owner"] is None or uint(side["owner"])),
                "wrong partner identity")
        birth, source = side["birth"], side["source"]
        if birth is None:
            require(source is None, "producer without partner birth")
            continue
        require(side["owner"] is not None and not (advanced and side is observed)
                and isinstance(birth, dict) and uint(birth.get("step")) and 0 < birth["step"] < r["step"]
                and isinstance(source, dict) and same(source.get("step"), birth["step"]),
                "unbound partner birth")
        sources.append(source)
    missing = observed["owner"] is None
    collision = not missing and planned is not None and not same(planned["birth"], observed["birth"])
    friendly = observed["owner"] == e["seat"]
    wrong_owner = not missing and friendly == (r["kind"] == "condemn_heretic")
    require(("missing_target" in flags) == (not advanced and missing)
            and ("partner_collision" in flags) == (not advanced and collision)
            and ("wrong_target" in flags) == (not advanced and (collision or wrong_owner)),
            "wrong partner disposition")
    return sources


def invalidated_consumer(flags, reconstructed, difference):
    """Mirror the Rust sampler, after joining the probes and operand flags."""
    return (difference and reconstructed and "advanced" not in flags
            and bool(flags & {"authority_unavailable", "missing", "wrong_owner", "id_collision",
                              "wrong_target", "missing_target"}))


def check_exact_effect(request, fields):
    """Verify the four retained economic states underlying exact credit."""
    require(request["reconstructed"] and request["legacy_covered"]
            and len(request["choices"]) == 1 and request["choices"][0][2] is None
            and not set(request["flags"]).intersection(
                {"partial", "noop", "unknown_effect", "expansion", "refusal", "advanced"})
            and fields.keys() >= {"prerequisites", "projected_effect", "actual_effect"},
            "exact effect without a reconstructed successful request")
    expected, observed = fields["prerequisites"]
    start, end = fields["projected_effect"]
    actual_start, actual_end = fields["actual_effect"]
    required = {"gold", "faith", "government", "cards", "strategic", "routes", "titles", "war"}
    require(all(isinstance(panel, dict) and panel.keys() >= required
                and uint(panel["routes"]) and isinstance(panel.get("trade_routes", []), list)
                and panel["routes"] == len(panel.get("trade_routes", []))
                for panel in (start, end))
            and same(expected, start) and same(observed, actual_start)
            and same(start, actual_start) and same(end, actual_end),
            "exact effect contradicts economic evidence")


def check_samples(row, events, counts):
    """A sparse stream may omit producers. Every retained description must agree."""
    retained, descriptions, choices = {}, {}, {}
    sampled, refusals, branching = Counter(), Counter(), Counter()
    melee = Counter()
    automatic = {}
    invalidated = set()
    cutoffs, lost = {}, set()
    first = effect = None
    local = {}
    current = counts["attribution_diagnostics"] == 2

    def keep(step, **record):
        require(uint(step) and step > 0 and step not in retained, "duplicate source step")
        retained[step] = record

    def selected(step, decision, count, action, error, turn):
        require(step not in choices and uint(decision) and decision < row["coverage"]["decisions"],
                "duplicate or out of range selection")
        choices[step] = decision
        branching[count] += 1
        if error is not None:
            refusals[compact([turn, action], sort=True)] += 1

    for e in events:
        status = e["status"]
        data = fields(e)
        if status in ("synthetic_ends", "capture_fallbacks", "cap_end", "auto_single", "dead_end", "autopilot"):
            step = data["step"][1]
            keep(step, turn=e["turn"], action=e["action"], source=status)
            if status in ("synthetic_ends", "capture_fallbacks"):
                require(e["index"] == 0 and e["refused"] is False and e["error"] is None
                        and e["source"] == "fallback" and e["seat"] == row["key"]["seat"], "invalid fallback")
                selected(step, e["decision"], e["prefix_len"], e["action"], None, e["turn"])
            else:
                automatic[step] = data["state"]
                retained[step]["error"] = e["error"]
            continue
        if status != "request":
            continue
        r = data["request"][1]
        step, primary, flags, kind = r["step"], r["primary"], set(r["flags"]), r["kind"]
        difference, survived = survival(e, r, data, current)
        if current:
            if kind in STRIKES:
                records = check_strike(e, r)
                strike.check_execution(records, r, e, data)
            if "exact" in flags:
                check_exact_effect(r, data)
            # One fork supplies the entire plan, including entries logged
            # after M has ended its turn. The producer freezes the last M
            # state. It never consults a later opponent board for this tail.
            plan = e["plan"]
            if plan in lost:
                require(not r["reconstructed"] and not r["aligned_prefix"] and not r["links"],
                        "lost projection became available within one plan")
                # The order which failed can have a known input. Later
                # orders retain only the observed half of each operand.
                require(all(field["before"] is None for field in e.get("units", ())
                            if field["field"] in ("birth", "birth_source", "partner_inputs")),
                        "stale projected operand after reconstruction failed")
            if not r["reconstructed"]:
                require(not {"prerequisites", "projected_effect"}.intersection(data)
                        and ("faith_probe" not in data or same(data["faith_probe"][0], {"reconstructed":False}))
                        and all(field["field"] != "projected" for field in e.get("queues", ()))
                        and all(field["field"] != "projected_target" for field in e.get("captures", ())),
                        "projected output without a reconstructed order")
                lost.add(plan)
            if "advanced" in flags:
                before, after = data["state"]
                frozen = (e["turn"], e["decision"], r["prior_auto"], before)
                require(not r["links"] and same(before, after)
                        and (plan not in cutoffs or not r["aligned_prefix"])
                        and same(cutoffs.setdefault(plan, frozen), frozen),
                        "changed state, decision or dependency after advancement")
            else:
                require(plan not in cutoffs, "resumed a plan after advancement")
        if current and "advanced" in flags and r["prior_auto"] is not None:
            cutoff = r["prior_auto"]["step"]
            if cutoff in automatic:
                before, after = automatic[cutoff]
                require(same(data["state"], (before, before))
                        and ("survival" not in data or same(data["projected_vs_actual"][1], after)),
                        "detached automatic transition")
        require(e["seat"] == row["key"]["seat"] and r["prior"] == first
                and r["first"] == (first is None and difference)
                and r["consequential"] == (effect is None and survived)
                and ("prior_divergence" in flags) == (first is not None)
                and ("post_treatment" in flags) == (r["local"] is not None), "incorrect break order")
        if r["first"]:
            first = step
        if r["consequential"]:
            effect = step
        # The first difference of an individual turn need not have been sampled.
        start = local.get(e["plan"], r["local"])
        require(r["local"] == start and r["turn_first"] == (start is None and difference),
                "inconsistent turn attribution")
        if difference:
            local[e["plan"]] = start or step
        if survived:
            sampled["consequential_turn."+primary] += 1
        exact = bool(r["choices"]) and "expansion" not in flags
        keep(step, turn=e["turn"], action=e["action"], decision=e["decision"], offset=e["order_offset"],
             kind=kind, primary=primary, executed=exact and e["error"] is None,
             known=r["reconstructed"], parent=e["parent"], root=r["root"]["step"],
             inputs={k: v and v["step"] for k, v in r["links"].items()})
        if current and invalidated_consumer(flags, r["reconstructed"], difference):
            invalidated.update(source["step"] for source in r["links"].values() if source is not None)
        births = ()
        if current and kind == "attack":
            births, reason = melee_witness(e, r, flags, sampled)
            if reason is not None:
                melee[reason] += 1
        elif current and kind in PARTNERS:
            births = partner_witness(e, r, flags)
        for source in [r["root"], r["prior_auto"], *r["links"].values(), *r["ancestors"], *births]:
            if source is not None:
                require(same(descriptions.setdefault(source["step"], source), source),
                        "conflicting source descriptions")
        for i, ((_, action, error), (sub, decision, size)) in enumerate(zip(r["choices"], r["decisions"], strict=True)):
            selected(sub, decision, size, action, error, e["turn"])
            if i:
                keep(sub, turn=e["turn"], action=action, parent=step, source="expansion", root=r["root"]["step"])
        sampled["kind."+kind+"."+primary] += 1
        sampled.update("flag."+flag for flag in flags)
        if exact and current:
            sampled[("applied_kind." if e["error"] is None else "refused_kind.") + kind] += 1
        if "expansion" in flags:
            moved = len(r["choices"]) > int(e["refused"])
            require(not (r["legacy_covered"] or r["pre_advance_arrival"]) or moved,
                    "arrival without movement")
            sampled["expansion_steps"] += len(r["choices"])
            sampled["expansion_refusals"] += int(e["refused"])
            sampled["expansion_arrivals"] += int(r["legacy_covered"])
            sampled["pre_advance_arrivals"] += int(r["pre_advance_arrival"])
            sampled["partial_expansions"] += int(moved and not r["legacy_covered"])
        if kind == "produce" and "advanced" not in flags:
            prod = data["production"][1]
            sampled[f"production.cross.{prod['family']}.{prod['real']}.{prod['view']}.{primary}"] += 1
            sampled[f"production.changes.{prod['prior_changes']}"] += 1
    if current:
        # Other kinds are sampled. Rust retains every melee request, including
        # attempts that were refused and requests after the turn ended.
        cov = row["coverage"]
        require(all(Counter(totals(sampled, prefix)) == Counter(totals(counts, prefix))
                    for prefix in ("attack.", "kind.attack."))
                and sum(totals(sampled, "attack.birth.").values()) == cov["requested"].get("attack", 0)
                and sampled["applied_kind.attack"] == counts["applied_kind.attack"] == cov["covered"].get("attack", 0)
                and sampled["refused_kind.attack"] == counts["refused_kind.attack"]
                == sum(action["type"] == "attack" for _, action in cov["refusals"]),
                "missing melee witness or inconsistent attack totals")
        require(len(invalidated) == counts["invalidated_producers"], "missing invalidated producers")
    for step, desc in descriptions.items():
        if step in retained:
            require(all(k in desc and same(desc[k], v) for k, v in retained[step].items()),
                    "producer contradicts retained action")
    ordered = [choices[step] for step in sorted(choices)]
    require(ordered == sorted(set(ordered)), "learner decision repeated or reordered")
    recorded = Counter(compact(item, sort=True) for item in row["coverage"]["refusals"])
    require(not (refusals - recorded) and not (sampled - counts)
            and not (branching - Counter(dict(row["ttm_detail"]["branching"]))), "sample exceeds totals")
    return melee


def historical_m(path=HISTORICAL_M):
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == HISTORICAL_M_SHA, "changed historical M controls")
    document = decode(data)
    require(document["schema"] == "task29.reconciliation/1" and document["pin"] == PIN
            and document["base"] == BASE and document["history_sha256"] == sha(ROOT / "results/ttm_basic_t250.jsonl"),
            "wrong historical M evidence")
    controls = {}
    for row, key in zip(document["fog"], keys(fog_only=True), strict=True):
        slot = case(key)
        require(same([row["seed"],row["seat"]],slot[:2]), "historical M case key")
        controls[slot] = row
    return controls


def historical_difference(row, terminal, control, melee=None):
    """Compare one fog key, normalizing Task 24's sparse reasons to zero."""
    counts, coverage = row["ttm_detail"]["counters"], row["coverage"]
    reasons = ("ended", "past_k", "refused", "unit_missing", "no_moves", "other")
    baseline = dict(ended=0, past_k=0, refused=0)
    baseline.update(control["melee"])
    expected = {k:baseline[k] for k in ("requested", "covered", "missed", *reasons)}
    expected.update(control["M"])
    observed = {k:coverage[k].get("attack", 0) for k in ("requested", "covered")}
    observed.update(missed=counts.get("attack.missed", 0), game=terminal["game"], log=terminal["log"])
    known = dict(ended=counts.get("attack.advanced", 0), refused=counts.get("attack.refusal", 0),
                 unit_missing=counts.get("attack.historical_missing", 0))
    if melee is None:
        # The faith report rechecks a verified chain using only its counters.
        # They identify unowned overflows, but cannot classify any remaining
        # owned misses. Only accept this projection when it exhausts all misses.
        melee = dict(known, past_k=counts.get("attack.overflow_unowned", 0))
    require(melee.keys() <= set(reasons) and all(uint(n) for n in melee.values())
            and sum(melee.values()) == observed["missed"]
            and all(melee.get(k, 0) == n for k, n in known.items())
            and melee.get("past_k", 0) >= counts.get("attack.overflow_unowned", 0),
            "missing or inconsistent historical melee observations")
    observed.update({k:melee.get(k, 0) for k in reasons})
    return {k:dict(expected=v, observed=observed[k]) for k,v in expected.items() if not same(v,observed[k])}


def hypothesis(fog, discrepancies=()):
    measured = [fog["attack.historical_missing"], fog["attack.missed"]] if fog["attribution_diagnostics"] else None
    aggregate = None if measured is None else measured == [677,687]
    return dict(historical=[677, 687], observed=measured, aggregate_matches=aggregate,
                matches=aggregate and not discrepancies,
                at_cutoff=[fog["attack.cutoff_unowned"], fog["attack.advanced"]],
                absent_only=[fog["attack.absent_unowned"], fog["attack.absent"]])


def frozen_pair(row, expected):
    for field in ("native", "ttm", "coverage"):
        require(same(row[field], expected[field]), f"Task 16 drift in {field} for {row.get('key')}")


# The two archived green T3 runs produced this identical outcome + event
# stream (only wall_ns removed). No C run is eligible for legacy reading.
ARCHIVED_M_FIXTURE = "5b58078e07480a5002ab5159af6e85b9d68bfd0bc9265957fbcd7d9f64692564"
COMPARISONS = ("terminal", "terminal_board", "terminal_log", "next_order", "next_order_board",
               "next_turn", "next_turn_board")


def record_branch(counts, result):
    """Give every metric its own denominator, including missing checkpoints."""
    gate = result["gate"]
    counts["branches."+gate] += 1
    for metric in COMPARISONS:
        value = result[metric+"_changed"]
        require(value is None or type(value) is bool, "invalid comparison")
        for suffix, expected in (("changed", True), ("unchanged", False), ("unavailable", None)):
            counts[f"{metric}_{suffix}.{gate}"] += int(value is expected)


def switch_gate(trigger, request):
    """Replay the eligibility and priority tests in attribution::switch_gate."""
    flags, kind = set(request["flags"]), request["kind"]
    size, rank = trigger["prefix_len"], trigger["full_rank"]
    require(uint(size) and 0 < size <= 512 and not flags & {"advanced","mandatory","c10","cap"},
            "ineligible switch")
    if "overflow" in flags:
        require(uint(rank) and rank >= size == 512, "not an overflow")
        return "overflow"
    require(rank is None and size < 512 and "view_unavailable" not in flags, "already offered or blocked")
    queue = flags & {"same_front", "repeat_city"}
    if "view_unlisted" in flags:
        if kind == "move_to":
            return "move_to_endpoint"
        require(kind == "produce" and not queue, "unlisted switch without an eligible site")
        return "site"
    if "family" in flags:
        require(kind != "produce", "production is in the menu family")
        return "family"
    require(kind == "produce" and len(queue) == 1, "ambiguous queue restriction")
    return queue.pop()


def branch_provenance(row, event, data):
    """Validate both arms, including the toggle with no separate outcome row."""
    seat = row["key"]["seat"]
    captures = fields(event, "captures")
    require(set(captures) == {"military_provenance"}
            and captures["military_provenance"][0] == row["ttm_detail"]["military_provenance"],
            "detached capture provenance")
    for summary, raw, final in zip(data["summary"], captures["military_provenance"], data["state"], strict=True):
        _validate_arm(summary, seat, row["key"]["max_turns"], "counterfactual")
        validate_state(final)
        require(summary["turn"] >= event["turn"] and final["log_len"] >= data["switch"][0]["log_len"],
                "intervention after termination")
        validate_capital_verdict(summary, raw, seat)


def validate_capital_verdict(summary, raw, seat):
    """Check ordered capital transfers and the pinned domination judge's winner precedence."""
    require(isinstance(raw, str), "missing capital history")
    facts = decode(raw)
    require(isinstance(facts, dict) and set(facts) == {"original_capital_id", "capital_changes"},
            "malformed capital history")
    ids, changes = facts["original_capital_id"], facts["capital_changes"]
    require(isinstance(ids, list) and len(ids) == 3 and ids[2] is None and isinstance(changes,list)
            and all(x is None or uint(x) and x < 2**32 for x in ids), "malformed capital IDs")
    owners = {city:i for i,city in enumerate(ids) if city is not None}
    require(len(owners) == sum(x is not None for x in ids), "duplicated original capital")
    for change in changes:
        require(isinstance(change, dict) and set(change) == {"city","from","to","military"}
                and type(change["military"]) is bool and uint(change["city"])
                and uint(change["from"]) and uint(change["to"]) and change["to"] < len(ids)
                and owners.get(change["city"]) == change["from"] != change["to"],
                "invalid capital transfer")
        owners[change["city"]] = change["to"]
    if summary["winner"] is not None:
        # Match domination::verdict::classify, including a rival victory
        # before either major has founded its first capital.
        incoming = [v for v in changes if v["to"] == seat]
        military = all(v["military"] for v in incoming) and any(v["city"] != ids[seat] for v in incoming)
        verdict = 3 if None in ids[:2] else 1 if summary["winner"] != seat else 0 if military else 4
        require(summary["verdict"] == verdict, "winner contradicts capital transfers")
    return facts


def compare_branch(data, activated, *, legacy=False):
    """Log drift, board fingerprints and terminal summaries answer distinct questions."""
    def board(a, b):
        return any(a[k] != b[k] for k in ("game", "fog_memory", "without_notes"))

    result = dict.fromkeys(name+"_changed" for name in COMPARISONS)
    if activated:
        a, b = data["state"]
        result["terminal_changed"] = not same(*data["summary"])
        result["terminal_board_changed"] = board(a, b)
        result["terminal_log_changed"] = any(a[k] != b[k] for k in ("log", "log_len"))
        # Archived attempts and Advance exits cannot establish these boundaries.
        if legacy:
            return result
        for name, key in (("next_order", "action"), ("next_turn", "terminal")):
            x, y = data[name]
            if (x is None or y is None or x["state"] is None or y["state"] is None
                    or (x["turn"], x["seat"]) != (y["turn"], y["seat"])
                    or name == "next_order" and x["log_index"] != y["log_index"]):
                continue
            # A refusal can move the decision counter or make the same EndTurn
            # automatic. Compare the successful order and its effects directly.
            result[name+"_changed"] = not same(x[key], y[key]) or not same(x["state"], y["state"])
            result[name+"_board_changed"] = board(x["state"], y["state"])
    return result


def validate_switch(row, requests, e, data, *, legacy):
    """Match the one toggle to its pre-treatment request and both continuations."""
    trigger = requests.get(e["parent"])
    require(trigger and same(trigger["action"], e["action"])
            and trigger["seat"] == e["seat"] == row["key"]["seat"]
            and trigger["turn"] == e["turn"] and same(data["summary"][0], row["ttm"])
            and "next_order" in data and "next_turn" in data,
            "counterfactual prefix or continuation mismatch")
    trigger_data = fields(trigger)
    left, right = data["aligned_prefix"]
    request = trigger_data["request"][1]
    require(set(left) == {"step","turn","orders","decision","pending","tensors"}
            and uint(left["orders"]) and uint(left["decision"]) and uint(left["step"]) and uint(left["turn"])
            and re.fullmatch("[0-9a-f]{64}", left["pending"])
            and same(trigger_data["state"][0], data["switch"][0]) and request["aligned_prefix"]
            and same(left, right) and left["step"] == e["parent"]
            and left["turn"] == e["turn"] and left["orders"] == e["order_offset"]
            and left["pending"] == data["switch"][1]["pending"]
            and left["tensors"] == request["tensor_sha256"]
            and left["decision"] == trigger["decision"] == e["decision"],
            "counterfactual changed the pre-state")
    gate = data["switch"][1]["gate"]
    require(gate == switch_gate(trigger, request), "misclassified intervention")
    branch_provenance(row, e, data)
    if legacy:
        require("intervention_result" not in data and all(data["next_order"]) and all(data["next_turn"])
                and same(data["next_order"][1]["action"], e["action"])
                and all(o["decision"] == left["decision"] for o in data["next_order"]),
                "invalid archived intervention")
        for value in (*data["next_order"], *data["next_turn"]):
            validate_state(value["state"])
        return gate
    validate_continuation(trigger, e, data, gate, row["key"]["max_turns"])
    return gate


def validate_continuation(trigger, e, data, gate, limit):
    trigger_data = fields(trigger)
    request = trigger_data["request"][1]
    left = data["aligned_prefix"][0]
    require("intervention_result" in data, "missing intervention result")
    start = data["switch"][0]
    validate_state(start)
    first_index = start["log_len"]
    rank = trigger["full_rank"] if gate == "overflow" else trigger["prefix_len"]
    toggle = [rank, e["action"], trigger_data["clone_apply"][1]["real"]["error"]]
    choices = request["choices"]
    # A switch starts with the learner pending. Its seat must log a
    # successful order (possibly an automatic end) before an AI can act.
    # The subsequent world-turn wrap can happen in an opaque AI batch.
    order_sources = {"learner", "autopilot", "auto_single", "cap_end", "dead_end"}
    turn_sources = order_sources | {"ai_log", "ai_fallback"}
    result_fields = {"status", "decision", "index", "action", "error", "state"}
    order_fields = {"source", "seat", "turn", "decision", "index", "log_index", "action", "state"}
    turn_fields = {"source", "turn", "seat", "terminal", "state"}
    # For a multi-step expansion the request's final state brackets
    # every choice. Only the first choice is the intervention result.
    for i, choice in enumerate((choices[0] if choices else [None, None, None], toggle)):
        result = data["intervention_result"][i]
        status = "skipped" if choice[0] is None else "refused" if choice[2] is not None else "applied"
        require(isinstance(result, dict) and set(result) == result_fields
                and result["status"] == status and same(result["decision"], left["decision"])
                and same([result["index"], result["action"], result["error"]], choice)
                and (status == "applied" or same(result["state"], start))
                and (i == 1 or len(choices) > 1 or same(result["state"], trigger_data["state"][1])),
                "detached intervention result")
        validate_state(result["state"])
        order, turn = data["next_order"][i], data["next_turn"][i]
        final = data["state"][i]["log_len"]
        final_turn = data["summary"][i]["turn"]
        if order is None:
            require(status != "applied" and final == first_index, "missing successful order")
        else:
            require(isinstance(order, dict) and set(order) == order_fields
                    and order["source"] in order_sources and same(order["seat"], e["seat"])
                    and same(order["turn"], left["turn"])
                    and uint(order["decision"]) and order["decision"] >= left["decision"] + (status == "refused")
                    and (uint(order["index"]) if order["source"] == "learner" else order["index"] is None)
                    and isinstance(order["action"], dict) and order["action"].get("type")
                    and (order["source"] not in {"cap_end","dead_end"}
                         or order["action"] == {"type":"end_turn"})
                    and same(order["log_index"], first_index) and first_index < final
                    and isinstance(order["state"], dict),
                    "invalid first successful order")
            validate_state(order["state"])
            require(order["state"]["log_len"] == first_index + 1
                    and (first_index + 1 < final or order["state"]["log"] == data["state"][i]["log"]),
                    "wrong order post-state")
            if status == "applied":
                require(order["source"] == "learner" and order["seat"] == e["seat"]
                        and all(same(result[k], order[k]) for k in ("decision", "index", "action", "state")),
                        "intervention omitted from successful orders")
        if turn is None:
            require(final_turn == left["turn"], "missing turn boundary")
        else:
            require(isinstance(turn, dict) and set(turn) == turn_fields
                    and turn["source"] in turn_sources and uint(turn["seat"]) and turn["seat"] < 3
                    and uint(turn["turn"]) and turn["turn"] == left["turn"] + 1 <= final_turn
                    and type(turn["terminal"]) is bool and order is not None
                    and (turn["turn"] <= limit or turn["terminal"])
                    and (not turn["terminal"] or turn["turn"] == final_turn)
                    and (turn["state"] is not None or turn["source"] == "ai_log"),
                    "invalid first turn boundary")
            if turn["state"] is not None:
                validate_state(turn["state"])
                length = turn["state"]["log_len"]
                # Finalization can change the board without appending an order.
                require(first_index < length <= final and (not turn["terminal"] or length == final)
                        and (length < final or turn["state"]["log"] == data["state"][i]["log"]),
                        "wrong turn post-state")
                if length == first_index + 1:
                    require(order["action"]["type"] == "end_turn" and order["source"] == turn["source"]
                            and same(order["state"], turn["state"]),
                            "turn boundary disagrees with first order")


def check_native_m_log(row, events, e, expected):
    """Join the first changed successful M order to the native tail and any retained step.

    M stores the log entry before emitting its covering request. The first
    expanded Move can differ from the request's MoveTo. AI snapshots cover
    the batch, whereas a single Env attempt brackets exactly one order.
    """
    data = fields(e)
    prefix, step = data["aligned"]
    native, actual = data["entry"]
    counts = row["ttm_detail"]["counters"]
    source = e["source"]
    require(uint(step) and step > 0 and same(prefix, counts["aligned_orders"])
            and same(native, expected) and reference.is_log_entry(actual)
            and not same(native, actual) and same(actual, [e["seat"], e["action"]]),
            "false native first difference")
    require(source in {"ai_log", "learner_attempt", "automatic"} and e["origin"] == "observed"
            and all(e[k] is None for k in ("refused", "error", "index", "full_rank", "plan",
                                           "parent", "frame", "end_cause"))
            and same(e["prefix_len"], 0) and (source == "ai_log") == (e["seat"] != row["key"]["seat"]),
            "invalid native M log source")
    start, end = reference.log_lengths(e)
    require(end <= counts["successful_orders"], "M log entry past the terminal boundary")
    if source == "ai_log":
        location(e)  # Only the offset within the enclosing AI batch is entry-specific.
        require(counts.get("ai_batches", 0) > 0, "missing opponent batch")
    else:
        require(start == prefix and end == start + 1 and same(e["order_offset"], 0),
                "detached M attempt span")
        if source == "learner_attempt":
            require(e["decision"] < row["coverage"]["decisions"], "missing learner decision")
        else:
            require(sum(totals(counts, "automatic.").values()) > 0, "missing automatic attempt")

    # The stream is sparse. Some changed log entries have no retained
    # request. Where both exist, join on either identifier to catch a
    # shifted decision as well as a changed step.
    for event in events:
        parts = fields(event)
        if event["status"] == "request":
            request = parts["request"][1]
            decisions = request["decisions"]
            if request["step"] == step:
                require(decisions and decisions[0][0] == step, "M log names a skipped request")
            for i, ((sub, decision, _), (_, action, error)) in enumerate(
                    zip(decisions, request["choices"], strict=True)):
                if sub != step and (source != "learner_attempt" or decision != e["decision"]):
                    continue
                require(source == "learner_attempt" and sub == step and decision == e["decision"]
                        and event["turn"] == e["turn"] and error is None and same(action, e["action"]),
                        "M log contradicts retained choice")
                # Intermediate snapshots of a multi-step move are not recorded.
                for side, boundary in enumerate((i == 0, i == len(decisions) - 1)):
                    if boundary:
                        require(same(data["state"][side], parts["state"][side]),
                                "M log contradicts request boundary")
        elif "step" in parts:
            fallback = event["status"] in {"synthetic_ends", "capture_fallbacks"}
            if parts["step"][1] == step or (fallback and source == "learner_attempt"
                                             and event["decision"] == e["decision"]):
                # Env receives synthetic/capture fallbacks through step(index).
                require(source == ("learner_attempt" if fallback else "automatic")
                        and same(parts["step"][1], step) and same(parts["state"], data["state"])
                        and event["turn"] == e["turn"] and same(event["action"], e["action"])
                        and event["error"] is None and event["decision"] == e["decision"],
                        "M log contradicts retained automatic or fallback order")


def inspect_m(row, events, *, legacy=False):
    counts = check_m(row)
    require(not any(k.startswith(("branches.", "next_order_", "next_turn_", "terminal_")) for k in counts),
            "reports cannot be supplied as raw counters")
    if legacy:
        require(not counts["attribution_diagnostics"] and digest([row, events]) == ARCHIVED_M_FIXTURE,
                "unauthenticated archived M fixture")
    else:
        require(counts["attribution_diagnostics"] == 2, "missing M diagnostics")
    requests = {}
    switches = []
    first = effect = last_location = None
    statuses = Counter(e["status"] for e in events)
    prefix = counts["aligned_orders"]
    expected, aligned = fields(events[-1])["aligned"]
    native_orders = row["native_detail"]["counters"]["successful_orders"]
    require(prefix <= min(counts["successful_orders"], native_orders)
            and same(aligned, prefix)
            and (expected is None if prefix == native_orders else reference.is_log_entry(expected))
            and statuses["native_first_log"] == int(prefix < counts["successful_orders"])
            and all(statuses[k] == counts[k] <= 1 for k in
                    ("native_first_log", "native_first_boundary", "native_notes_drift")),
            "wrong native boundary or success prefix")
    for e in events:
        data = fields(e)
        if e["status"] == "request":
            r = data["request"][1]
            step = r["step"]
            flags = r["flags"]
            require(uint(step) and step > max(requests, default=0)
                    and uint(e["plan"]) and e["plan"] < row["coverage"]["turns"]
                    and r["primary"] == next((p for p in PRIORITY if p in flags), None)
                    and counts["kind."+r["kind"]+"."+r["primary"]] > 0
                    and len(flags) == len(set(flags)) and all(counts["flag."+s] > 0 for s in flags)
                    and (e["parent"] is None or 0 < e["parent"] < step)
                    and r["root"]["step"] <= step
                    and all(v is None or v["step"] < step for v in r["links"].values()),
                    "wrong request step, source or disposition")
            position = e["plan"], e["order_offset"]
            require(last_location is None or position > last_location, "duplicate or reordered plan request")
            last_location = position
            if r["first"]:
                require(first is None and counts["first_game."+r["primary"]] == 1, "wrong first break")
                first = step
            if r["consequential"]:
                require(effect is None and counts["consequential_game."+r["primary"]] == 1
                        and data["survival"][1]["consequential"], "wrong consequential break")
                effect = step
            request_join(e, r, data, row["coverage"]["decisions"])
            requests[step] = e
        elif e["status"] == "native_first_log":
            check_native_m_log(row, events, e, expected)
        elif e["status"] in ("counterfactual", "unknown_counterfactual"):
            switches.append(e)
        else:
            require(e["status"] in {"native_notes_drift", "native_first_boundary", "autopilot", "cap_end",
                                     "auto_single", "dead_end", "terminal", "synthetic_ends", "capture_fallbacks"},
                    "unknown M event")
    for name in ("cap_end", "auto_single", "dead_end", "autopilot", "synthetic_ends", "capture_fallbacks"):
        key = name if name in {"synthetic_ends", "capture_fallbacks"} else "automatic." + name
        require(statuses[name] == int(bool(counts[key])), "missing or duplicate automatic or fallback")
    require(len(switches) == 1 and fields(events[-1])["first"] == (first, effect)
            and bool(first) == bool(sum(totals(counts, "first_game.").values()))
            and bool(effect) == bool(sum(totals(counts, "consequential_game.").values())),
            "detached first witness")
    melee = check_samples(row, events, counts)
    e = switches[0]
    data = fields(e)
    require(data["state"][0] == fields(events[-1])["state"][1], "detached counterfactual terminal")
    if e["status"] == "counterfactual":
        gate = validate_switch(row, requests, e, data, legacy=legacy)
    else:
        require(e["before"] == e["after"] and e["parent"] is None and set(data) == {"state"}
                and same(*data["state"]), "unperturbed replay drift")
        gate = "unknown"
    return dict(first=first, consequential=effect, gate=gate, step=e["parent"], melee=melee,
                **compare_branch(data, gate != "unknown", legacy=legacy),
                native_order_prefix=prefix, native_first=next((location(x) for x in events if x["status"].startswith("native_")), None))


def check_maps(directory):
    require(not list(directory.glob("*.partial")), "partial M shards")
    require({p.name for p in directory.iterdir() if p.is_dir()} == set(map(str, PANEL)), "M map set")


def map_shard(directory, seed):
    path = directory / str(seed)
    names = ("outcomes.jsonl", "uses.jsonl", "events.jsonl", "samples.jsonl")
    require(read(path / "sha256.json") == {n:sha(path / n) for n in names}
            and not (path / "samples.jsonl").stat().st_size, "changed shard or learner sample")
    rows = list(lines(path / "outcomes.jsonl"))
    check_keys(rows, map_keys(seed))
    require(same(list(lines(path / "uses.jsonl")), [r["key"] for r in rows]), "use order")
    yield from groups(lines(path / "events.jsonl"), rows)


def shards(directory):
    check_maps(directory)
    for seed in PANEL:
        yield from map_shard(directory, seed)


def schedule():
    for key in keys():
        for stage in ("N", "M", "M-toggle"):
            yield dict(seed=key["seed"], role="dev", stage=stage, seat=key["seat"], fog=key["fog_honest"])


def by_map(starts):
    maps = defaultdict(list)
    for start in starts:
        maps[start["seed"]].append(start)
    return maps


def parse_starts(raw, *, standalone=False):
    markers = []
    for line in raw.decode().splitlines():
        tags = re.findall(r"av2_\w+\s+start\b", line)
        if tags:
            match = re.search(r"av2_controls start (\d+) (\S+) seat=([01]) fog=(true|false)$", line)
            require(len(tags) == 1 and match and (not standalone or match.start() == 0),
                    "invalid physical start marker")
            seed, stage, seat, fog = match.groups()
            markers.append(dict(seed=int(seed), stage=stage, seat=int(seat), fog=fog == "true", role="dev"))
    return markers


def parallel_starts(directory, stderr):
    """Check each raw log before joining in map order. No cross-map time order is implied."""
    require({p.name for p in directory.glob("*.stderr")} == {f"{s}.stderr" for s in PANEL},
            "wrong set of map logs")
    expected = by_map(schedule())
    markers, hashes = [], {}
    with stderr.open("rb") as merged:
        for seed in PANEL:
            path = directory / f"{seed}.stderr"
            require(path.is_file() and not path.is_symlink(), "missing local worker log")
            data = path.read_bytes()
            actual = parse_starts(data, standalone=True)
            require(data.endswith(b"\n") and same(actual, expected[seed]), f"wrong physical starts for map {seed}")
            require(merged.read(len(data)) == data, "dispatcher and worker logs differ")
            hashes[path.name] = hashlib.sha256(data).hexdigest()
            markers.extend(actual)
        require(not merged.read(1), "extra dispatcher log bytes")
    return markers, hashes


def check_stdout(directory, stdout):
    with stdout.open("rb") as f:
        for seed in PANEL:
            payload = (directory / str(seed) / "outcomes.jsonl").read_bytes()
            require(payload and f.read(len(payload)) == payload, "dispatcher and shards differ")
        require(not f.read(1), "extra dispatcher output")


def constructor_receipt(root, directory, build):
    """Join the reconciled ledger to the coordinator's pre-launch plan and raw child logs.

    Guard27 writes these before asking for a report. Do not require the final
    verified.json, which can only be written after this audit succeeds.
    """
    dev = root.parent / "dev"
    planned, observed = read(dev / "plan.json"), read(dev / "observed.json")
    manifest = directory / "run.json"
    spec = read(manifest)
    workers = spec["workers"]
    require(type(workers) is int and workers in WORKERS and same(spec["build"], build),
            "wrong constructor manifest")
    starts = list(schedule())
    source, argv = planned["source"], planned["argv"]
    require(len(starts) == 600 and same(planned["plan"], starts) and same(observed["starts"], starts)
            and same(observed["exit"], 0) and len(argv) == 6 and Path(argv[0]).name == "v2lab"
            and argv[1:3] == ["causes", "--root"] and argv[4:] == ["--workers", str(workers)]
            and Path(argv[3]).name == root.name and directory.parent == root / "causes"
            and planned["binary_sha256"] == build["binary_sha256"]
            and planned["build_log"] == sha(root.parent / "build-lab.log")
            and source["head"] == build["repo_commit"] and source["dirty"] == source["simulator_dirty"] == ""
            and source["pin"] == source["simulator"] == source["gitlink"] == PIN
            and source["cargo_lock"] == build["cargo_lock_sha256"]
            and source["simulator_lock"] == build["civvis_lock_sha256"], "wrong constructor plan or executable")
    # evidence() has checked the entire ledger chain and allocation. Also require
    # this exact run, including its prefix digest, not just an empty outstanding set.
    raw = (root / "ledger.jsonl").read_bytes()
    rows = raw.splitlines(keepends=True)
    require(hashlib.sha256(b"".join(rows[:3])).hexdigest() == planned["ledger"],
            "wrong pre-dispatch ledger")
    engineering = [dict(role="engineering", seed=100123, kind="game", row=None, episode=None)] * 4
    uses = [dict(role="dev", seed=s["seed"], kind="game", row=None, episode=None) for s in starts]
    require(all(observed[name] == sha(dev / (name+".log")) for name in ("stdout", "stderr")),
            "changed dispatcher output")
    if workers == 1:
        reservations = [("task27/dev", uses)]
        markers = parse_starts((dev / "stderr.log").read_bytes())
        extra = {}
    else:
        require(build.get("profile") == "release" and same(read(root / "protocol.json")["initializer"], build),
                "parallel evidence requires the initializing release")
        require(planned.get("marker_order") == "map" and planned.get("run_sha256") == directory.name == sha(manifest),
                "parallel plan differs from the run")
        reservations = [(f"task27/dev/{directory.name}/{s}", group) for s, group in by_map(uses).items()]
        markers, hashes = parallel_starts(directory, dev / "stderr.log")
        require(observed.get("map_stderr") == hashes, "changed map logs")
        extra = dict(workers=workers, marker_order="map", map_stderr=hashes)
    events = ("plan", "actual")
    records = [(event, "task27/engineering", engineering) for event in events]
    records.extend((event, key, group) for event in events for key, group in reservations)
    require(len(rows) == 1 + len(records), "wrong ledger length")
    for record, (event, key, group) in zip(rows[1:], records, strict=True):
        actual = decode(record)
        require(actual["id"] == key and actual["event"] == event and same(actual["uses"], group),
                "unrelated ledger or constructor count")
    require(same(markers, starts), "raw markers differ from recorded starts")
    check_stdout(directory, dev / "stdout.log")
    return dict(starts=len(markers), run_sha256=directory.name, ledger_sha256=hashlib.sha256(raw).hexdigest(),
                plan_sha256=sha(dev / "plan.json"), observed_sha256=sha(dev / "observed.json"),
                stdout_sha256=observed["stdout"], stderr_sha256=observed["stderr"], **extra)


def bind(root):
    """Never create or replace projections, shards, reservations or game outputs."""
    binding, _, _, _ = evidence(root)
    path = root / BINDING
    with path.open("xb") as f:
        f.write(compact(binding, sort=True) + b"\n")
    return sha(path)


def fresh_inputs(root):
    binding, *_ = evidence(root)
    require(read(root / BINDING) == binding and not (root / "causes").exists(),
            "a fresh, bound campaign is required")
    return binding


def bound_run(root, path, run, binding):
    """Apply identical manifest checks before reservation and after dispatch."""
    protocol = read(root / "protocol.json")
    spec = run_spec(path, run, "M", binding["split.json"], inputs=binding, protocol=digest(protocol))
    require(spec["build"]["rules_fingerprint"] == protocol["initializer"]["rules_fingerprint"],
            "rules mismatch")
    return spec


def check_plan(root, path, binary, *, workers=None):
    """Read a Rust preview. No reservation, simulated game or release clearance."""
    workers = worker_count(workers)
    binding = fresh_inputs(root)
    inputs = {**binding, BINDING: sha(root / BINDING)}
    run = sha(path)
    spec = bound_run(root, path, run, inputs)
    require(spec["workers"] == workers, "preview worker count mismatch")
    require(spec["build"]["binary_sha256"] == sha(binary), "preview belongs to another executable")
    return run


def report_text(matrix):
    fog = matrix["modes"]["fog"]
    verdict = "matches" if matrix["hypothesis"]["aggregate_matches"] else "differs from"
    result = [
        "# Task 27 · Basic 250 development audit", "",
        f"Run `{matrix['run_sha256']}` · **{matrix['reference_gate']}** for reference attribution. "
        "All 600 development starts reconcile. Independent reference clearance, task acceptance "
        "and confirmation remain on HOLD.", "",
        f"On fog, {fog['attack.historical_missing']} of {fog['attack.missed']} missed melee orders "
        f"met Task 24's missing-unit rule. This {verdict} the historical 677 of 687. "
        "The numerator excludes ended turns, past-K orders and refusals. "
        f"Of {fog['attack.advanced']} attacks after advancement, {fog['attack.cutoff_unowned']} "
        "lacked an owned actor at the cutoff. A matching number can still "
        "identify a different birth. "
        f"{len(matrix['historical_blockers'])} of 100 fog cases differ from Task 24 in attack counts "
        "or terminal game and log hashes. The matrix lists these separately from reference breaks.", "",
        "All 200 native and M summaries and Task 16 coverage records matched the frozen pairs. "
        "Legacy coverage includes expansion arrivals measured after advance. Exact effects exclude "
        "substitutions, partial movement and no-ops.", "",
        "| Mode | Cases | Turns | Requests | Legacy covered | Exact applied | Effects | Expansion steps | "
        "Pre-advance arrivals | Advanced tails | Decisions | Refusals |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for label, c in matrix["modes"].items():
        result.append(f"| {label} | " + " | ".join(str(c[k]) for k in (
            "cases", "turns", "requested", "covered", "exact_applied", "effect", "expansion_steps",
            "pre_advance_arrivals", "primary.advanced", "decisions", "refusals")) + " |")
    result.extend(["", "## First breaks", "",
                   "The first request difference includes changed or skipped orders. A consequential "
                   "difference needs a surviving change at an aligned boundary or a changed termination. "
                   "Private AI attempts remain unknown. Prior drift and post-treatment misses are separate flags. "
                   "Producer links identify dependencies. Only a matched one-change replay tests a terminal effect.",
                   "", "| Mode | Primary | Requests | First in game | First in turn | Consequential in game |",
                   "|---|---|---:|---:|---:|---:|"])
    for label, c in matrix["modes"].items():
        for name in PRIORITY:
            if c["primary."+name]:
                result.append(f"| {label} | {name} | " + " | ".join(str(c[p+"."+name]) for p in
                              ("primary", "first_game", "first_turn", "consequential_game")) + " |")
    result.extend(["", "## Matched interventions", "",
                   "At most one eligible request is changed per case. A movement endpoint bundles "
                   "admission and enumeration. Unknown means no eligible switch. Each cell shows "
                   "**changed / unchanged / unavailable** across all cases in that row. Missing, "
                   "opaque or unaligned boundaries cannot establish a match. The successful order "
                   "may follow a refused or skipped intervention.", "",
                   "| Mode | Gate | Cases | First success | First success board | Next turn | Next turn board | "
                   "Terminal log | Terminal board | Terminal summary |",
                   "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"])
    for label, c in matrix["modes"].items():
        for name, n in sorted(totals(c, "branches.").items()):
            counts = []
            for part in ("next_order", "next_order_board", "next_turn", "next_turn_board",
                         "terminal_log", "terminal_board", "terminal"):
                group = [c[f"{part}_{suffix}.{name}"] for suffix in ("changed", "unchanged", "unavailable")]
                require(sum(group) == n, "incomplete checkpoint counts")
                counts.append(" / ".join(map(str, group)))
            result.append(f"| {label} | {name} | {n} | " + " | ".join(counts) + " |")
    result.extend(["", "## Attack dependencies", "",
                   "The producer records the birth of the requested actor along the projected plan. "
                   "Unresolved births are explicit. A later loss can supersede the birth as the nearest cause.",
                   "", "| Mode | Producer | Requests | Missed |", "|---|---|---:|---:|"])
    for label, c in matrix["modes"].items():
        for name, n in sorted(totals(c, "attack.birth.").items()):
            result.append(f"| {label} | {name} | {n} | {c['attack.miss_birth.'+name]} |")
    result.extend(["", "## Production gates", "",
                   "Item and site membership use the same city and typed item, including formation tier. "
                   "Gates overlap. Effects here come from an isolated application on the real prefix.", "",
                   "| Gate | Full | Fog |", "|---|---:|---:|"])
    for name in sorted(set().union(*(totals(c, "production.") for c in matrix["modes"].values()))):
        if name.startswith("cross."):
            continue  # retain the full cross-tab in matrix.json
        result.append(f"| {name} | " + " | ".join(str(c["production."+name]) for c in matrix["modes"].values()) + " |")
    result.extend(["", "## Reference residuals", "",
                   f"{len(matrix['blockers'])} case and variant joins require investigation. "
                   "The matrix lists every blocking key. An observed omission explains the first break only. "
                   "Subsequent differences in winners or trajectories require separate interventions.",
                   "Task 25’s two all-seat reconstruction failures remain diagnosed separately. "
                   "The runs here used actual BasicAI batches.", "",
                   "| Variant | Mode | First mechanism | Cases |", "|---|---|---|---:|"])
    for key, count in sorted(matrix["reference"].items()):
        variant, label, mechanism = key.split(".")
        result.append(f"| {variant} | {label} | {mechanism} | {count} |")
    result.extend(["", "## Reading the evidence", "",
                   "Each chains.jsonl record carries a full key, run digests, the first reference event locations, "
                   "request steps, observed choices, producer links and one comparison or an explicit unknown. "
                   "AI log offsets count successful entries from zero within a batch. Both states bracket "
                   "the entire batch. Serialized view digests alone cannot verify learner input equality. "
                   "Use the embedded offline command for the corresponding witnesses. "
                   "A fresh simulation requires a new campaign reservation. Counts are descriptive, with both "
                   "seats clustered on 50 development maps. No labels are learner inputs.", ""])
    return "\n".join(result)


def _panel(root, consume):
    # Preserve diagnostics for previously completed attempts even after a
    # stricter reader discovers a blocker. A report never reserves a start.
    binding, frozen, records, endpoints = _read_evidence(root)
    require(read(root / BINDING) == binding, "input projection changed after binding")
    binding[BINDING] = sha(root / BINDING)
    dest = root / "causes"
    runs = [p for p in dest.iterdir() if p.is_dir()]
    require(len(runs) == 1 and re.fullmatch("[a-f0-9]{64}", runs[0].name), "expected one complete M run")
    directory = runs[0]
    run = directory.name
    spec = bound_run(root, directory / "run.json", run, binding)
    modes = {"full":Counter(), "fog":Counter()}
    historical = historical_m()
    receipt = constructor_receipt(root, directory, spec["build"])
    matrix = dict(schema="task27.matrix/2", pin=PIN, run_sha256=run, build=spec["build"],
                  constructor_receipt=receipt, upstream_clearance="unverified", acceptance="HOLD",
                  inputs_sha256=binding, modes=modes, reference=Counter(), blockers=[],
                  historical_controls_sha256=HISTORICAL_M_SHA, historical_blockers=[],
                  priority=PRIORITY, confirmation="HOLD", private_ai_attempts="unknown",
                  historical_sha256=sha(ROOT / "results/ttm_basic_t250.jsonl"))
    for row, events in shards(directory):
        key = row["key"]
        k = case(key)
        require(common(row, events, run, spec) == endpoints[k]["N"], f"wrong N source {k}")
        frozen_pair(row, frozen[k])
        require(same(row["ttm_detail"]["counters"].get("attribution_diagnostics"), 2),
                "stale M evidence")
        result = inspect_m(row, events)
        melee = result.pop("melee")
        if key["fog_honest"]:
            diff = historical_difference(row, events[-1]["after"], historical.pop(k), melee)
            if diff:
                matrix["historical_blockers"].append(dict(key=key, differences=diff))
        cov = row["coverage"]
        arm = row["ttm_detail"]
        c = modes[mode(key)]
        c.update(arm["counters"])
        c.update(cases=1, decisions=cov["decisions"], covered=sum(cov["covered"].values()),
                 refusals=len(cov["refusals"]), legacy_progress=cov["move_to_progress"],
                 overflows=arm["overflows"], caps=arm["caps"])
        record_branch(c, result)
        for name in ("requested", "covered", "produce"):
            c.update({name+"."+item:n for item, n in cov[name].items()})
        for v, ref in records[k].items():
            matrix["reference"][f"{v}.{mode(key)}.{ref['mechanism']}"] += 1
            if ref["blocking"]:
                matrix["blockers"].append(dict(key=key, variant=v, reason=ref["mechanism"], first=ref["first"]))
        command = f'python -m scripts.av2.causes --root "$OUT" --witness {k[0]} {k[1]} {k[2]}'
        chain = dict(schema="task27.chain/1", key=key, arm="M", run_sha256=run, replay=command,
                     reference=records[k], comparison=result, events=events,
                     native=row["native"], ttm=row["ttm"], coverage=cov, counters=arm["counters"])
        consume(row, chain)
    require(not historical and all(c["cases"] == 100 for c in modes.values())
            and sum(matrix["reference"].values()) == 1800, "incomplete matrix")
    matrix.update(hypothesis=hypothesis(modes["fog"], matrix["historical_blockers"]),
                  diagnostics="complete", integrity="verified",
                  reference_gate="HOLD" if matrix["blockers"] else "no unexplained reference break")
    return matrix


def _render(root, consume, observe=None):
    """Derive the two compact reports and stream canonical chain bytes once."""
    digest = hashlib.sha256()

    def emit(row, chain):
        data = compact(chain, sort=True) + b"\n"
        consume(data)
        digest.update(data)
        if observe is not None:
            observe(row, chain)

    matrix = _panel(root, emit)
    matrix["chains_sha256"] = digest.hexdigest()
    outputs = {"report.md": report_text(matrix).encode(),
               "matrix.json": (json.dumps(matrix, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()}
    return matrix, outputs


def verify_report(root, *, observe=None):
    """Rebuild from the ordered shards without staging files or replaying games.

    Observers may collect provisional statistics. Use them only after the
    final chain byte, matrix and report have all passed verification.
    """
    dest = root / "causes"
    with (dest / "chains.jsonl").open("rb") as chains:
        def compare(data):
            require(chains.read(len(data)) == data, "changed chains.jsonl record")

        matrix, outputs = _render(root, compare, observe)
        require(not chains.read(1), "trailing chains.jsonl bytes")
    for name, data in outputs.items():
        require((dest / name).read_bytes() == data, f"changed {name}")
    return _result(matrix)


def report(root, witness=None):
    if witness is not None:
        selected = []

        def remember(row, chain):
            if case(row["key"]) == witness:
                selected.append(chain)

        _panel(root, remember)
        require(len(selected) == 1, "witness outside C")
        selected[0]["reference_events"] = [e for e in lines(root / "reference/first.jsonl") if case(e["key"]) == witness]
        return selected[0]

    dest = root / "causes"
    require(all(not (dest / name).exists() for name in OUTPUTS), "refusing to overwrite evidence")
    # Keep staging outside the directory whose only subdirectory must be the run.
    with TemporaryDirectory(dir=root) as temporary:
        staging = Path(temporary)
        with (staging / "chains.jsonl").open("xb") as chains:
            matrix, outputs = _render(root, chains.write)
        require(sha(staging / "chains.jsonl") == matrix["chains_sha256"], "incomplete staged chains.jsonl")
        for name, data in outputs.items():
            (staging / name).write_bytes(data)
        for name in OUTPUTS:
            (dest / name).hardlink_to(staging / name)
    return _result(matrix)


def _result(matrix):
    return {**{k:matrix[k] for k in ("run_sha256", "reference_gate", "hypothesis", "diagnostics",
                                     "integrity", "upstream_clearance", "acceptance", "confirmation",
                                     "constructor_receipt", "historical_controls_sha256")},
            "blockers":len(matrix["blockers"]) + len(matrix["historical_blockers"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--workers", type=int, choices=WORKERS, help="expected --check-plan workers (AV2_WORKERS or 4)")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--reference-check", action="store_true", help="list blockers before binding, without writes")
    actions.add_argument("--bind", action="store_true")
    actions.add_argument("--verify", action="store_true", help="recompute and compare all closed reports without writes")
    actions.add_argument("--check-plan", nargs=2, type=Path, metavar=("RUN_JSON", "BINARY"),
                         help="check the exact v2lab check-causes --format json preview without dispatch")
    actions.add_argument("--witness", nargs=3, metavar=("SEED", "SEAT", "MODE"))
    actions.add_argument("--schedule", action="store_true", help="project a fresh panel in map order")
    args = parser.parse_args()
    if args.workers is not None and not args.check_plan:
        parser.error("--workers is only valid with --check-plan")
    if args.reference_check:
        result = reference_check(_read_evidence(args.root)[2])
        print(compact(result, sort=True).decode())
        if not result["ready"]:
            raise SystemExit(2)
    elif args.bind:
        print(bind(args.root))
    elif args.check_plan:
        print(check_plan(args.root, *args.check_plan, workers=args.workers))
    elif args.schedule:
        fresh_inputs(args.root)
        for start in schedule():
            print(compact(start).decode())
    else:
        k = None
        if args.witness:
            seed, seat, label = args.witness
            k = int(seed), int(seat), label
        result = verify_report(args.root) if args.verify else report(args.root, k)
        print(compact(result, sort=True).decode())
        if result.get("blockers"):
            raise SystemExit(2)


if __name__ == "__main__":
    main()
