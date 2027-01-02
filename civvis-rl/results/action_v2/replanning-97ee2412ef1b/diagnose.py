"""Offline Task 28 comparison. Python 3.9+, standard library only.

Run python3 -I -B diagnose.py /path/to/artifacts/action_v2 > evidence.json.
No imports from the worktree/auditor, subprocesses, network, or source writes.
The archived coordinator's delta list is used only to verify the result.
"""
import json
import sys
from collections import Counter, defaultdict
from copy import deepcopy
from hashlib import sha256
from itertools import zip_longest
from pathlib import Path

if not __debug__:
    raise RuntimeError("Run without -O so the evidence checks are active")
if len(sys.argv) != 2:
    raise SystemExit("expected path to the AV2 evidence directory")
artifacts = Path(sys.argv[1]).resolve()
bundle = artifacts / "84c162740bbd46356c6a85e6ce62a7f5dee8e417cc3ce43d8eafd5a9d3baba4d"
assert sha256((bundle / "SHA256SUMS").read_bytes()).hexdigest() == bundle.name
ROOT = bundle / "release28-01"
OLD = ROOT / "inputs/source/task28/task28-dispatch25"
NEW = ROOT / "attempt-01"
FROZEN = artifacts / "10bbd5e3783b4575ee53c8dc8cc0f2f9e1ecc6d861c1beefc3f35e503c6e3797/release/audit28.py"
BASE = "9fef1ac8e400be6d766adae98d1fb47806bdc456"
HEAD = "a14ebc190c02feea6e7e674368326556916181bf"
PIN = "0e087d42e7e21ccba2bf941a528bf305fc9da50f"
IGNORE = {"planning_ns", "replan_ns", "wall_ns", "cpu_ns", "run_sha256"}
REDACT = {"damage_dealt", "production_cost", "xp_bonus_pct", "free_upkeep",
          "extra_first_promotion", "linked_to", "levied_from", "levied_until"}
SEEDS = [100123, 100139]
UNATTEMPTED = {"cancelled", "advanced", "reversal", "prevented"}
STOP = {"sighting", "arrival", "reversal", "prevented", "unit_changed", "closing_player_changed"}


def file_sha(p):
    return sha256(p.read_bytes()).hexdigest()


def digest(x):
    return sha256(json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def unique(items):
    d = dict(items)
    assert len(d) == len(items)
    return d


def read(p):
    return json.loads(p.read_bytes(), object_pairs_hook=unique)


def rows(p):
    return [json.loads(line, object_pairs_hook=unique) for line in p.read_bytes().splitlines()]


def clean(x):
    # audit28.py:86. Do not remove gameplay fingerprints or executor counters.
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items() if k not in IGNORE}
    if isinstance(x, list):
        return [clean(y) for y in x]
    return x


def check_no_private_keys(x):
    if isinstance(x, dict):
        assert not x.keys() & REDACT
        for v in x.values():
            check_no_private_keys(v)
    if isinstance(x, list):
        for y in x:
            check_no_private_keys(y)


def load_panel(folder, head, profile):
    project = folder / "executor"
    bounds = read(project / "bounds.json")
    assert (bounds["role"], bounds["pin"], bounds["head"], bounds["profile"]) == ("engineering", PIN, head, profile)
    assert bounds["confirmation"] == "HOLD" and bounds["seeds"] == SEEDS
    cases, designs, paths, blocks = {}, {}, {}, []
    for stamp in sorted(project.glob("*/run.json")):
        run = read(stamp)
        run_id = stamp.parent.name
        assert file_sha(stamp) == run_id and run["seeds"] == SEEDS and run["workers"] == 1
        assert run["command"] == "executor" and run["build"]["repo_commit"] == head
        assert run["build"]["profile"] == profile and run["build"]["civvis_commit"] == PIN
        design = run["design"]
        variant = design["variant"]
        assert design["study"] == "engineering" and variant not in designs
        cfg = design["config"]
        assert cfg["civs"] == ["Rome", "Rome"] and cfg["city_states"] == 0 and not cfg["barbarians"]
        assert cfg["max_turns"] == 3 and cfg["k_max"] == 512
        if head == HEAD:
            assert design["settings"].pop("executor_diagnostics") == 3
        designs[variant] = design
        for seed in SEEDS:
            shard = stamp.parent / str(seed)
            assert read(shard / "sha256.json") == {f: file_sha(shard / f) for f in
                      ["events.jsonl", "outcomes.jsonl", "uses.jsonl", "samples.jsonl"]}
            assert (shard / "samples.jsonl").stat().st_size == 0
            blocks.append((shard / "outcomes.jsonl").read_bytes())
            events, outcomes = rows(shard / "events.jsonl"), rows(shard / "outcomes.jsonl")
            assert [o["key"] for o in outcomes] == rows(shard / "uses.jsonl") and len(outcomes) == 2
            assert all(e["key"] in [o["key"] for o in outcomes] for e in events)
            for seat, row in enumerate(outcomes):
                key, mode = row["key"], row["executor"]
                assert key["seed"] == seed and key["seat"] == seat and key["fog_honest"]
                assert row["run_sha256"] == run_id and row["variant"] == variant and mode == design["executor"]
                trace = [e for e in events if e["key"] == key]
                assert set(e["arm"] for e in trace) == {"N", mode}
                for label in ["N", mode]:
                    part = [e for e in trace if e["arm"] == label]
                    assert [e["sequence"] for e in part] == list(range(len(part)))
                ident = (variant, seed, seat)
                assert ident not in cases
                paths[ident] = str((shard / "events.jsonl").relative_to(ROOT))
                cases[ident] = clean(dict(row=row, events=trace))
    assert len(blocks) == bounds["verified_shards"] == 18
    assert b"".join(blocks) == (project / "fixtures.jsonl").read_bytes() == (folder / "stdout.jsonl").read_bytes()
    assert file_sha(project / "fixtures.jsonl") == bounds["fixtures_sha256"]
    assert len(cases) == bounds["cases"] == 36 and sum(len(v["events"]) for v in cases.values()) == bounds["events"]
    return cases, designs, paths, bounds


def menu(e):
    offers = [x for x in e["resources"] if x["field"] == "offered_prefix"]
    if e["index"] is None:
        assert not offers
        return None
    (offer,) = offers
    items = offer["before"]
    i = e["index"]
    assert offer["after"] is None and type(i) is int and i == e["full_rank"]
    assert 0 <= i < len(items) == e["prefix_len"] <= 512
    assert all(isinstance(x.get("type"), str) for x in items)
    assert digest(items[i]) == digest(e["action"])
    check_no_private_keys(items)
    return items


def report(e):
    (record,) = e["resources"]
    assert record["field"] == "executor"
    return record["after"]


def comparable(before, current):
    # audit28.py:106-131. Validate the extra N terminal and ordered offers first.
    prev, now = deepcopy(before), deepcopy(current)
    left = [e for e in prev["events"] if e["arm"] == "N"]
    right = [e for e in now["events"] if e["arm"] == "N"]
    assert left[-1]["end_cause"] == right[-1]["end_cause"] == "turn_cap"
    assert right[-1]["status"] == "terminal" and right[-2]["after"] == right[-1]["before"]
    assert right[-1]["after"]["log"] == right[-1]["before"]["log"]
    assert right[-1]["after"]["game"] != right[-1]["before"]["game"]
    left[-1]["end_cause"] = None
    assert left == right[:-1]
    for field in ["native", "native_detail", "ttm"]:
        assert prev["row"][field] == now["row"][field]
    now["events"].remove(right[-1])
    counters = now["row"]["ttm_detail"]["counters"]
    if counters["native_mismatches"] == 0:
        counters.pop("native_mismatches")
    for e in now["events"]:
        if menu(e) is not None:
            e["resources"] = [x for x in e["resources"] if x["field"] != "offered_prefix"]
        if e["status"] == "teacher_turn" and report(e)["native_mismatches"] == 0:
            report(e).pop("native_mismatches")
    return prev, now


def arm(item):
    return [e for e in item["events"] if e["arm"] != "N"]


def choices(item):
    return [e for e in arm(item) if e["index"] is not None]


def reports(item):
    return {e["turn"]: e for e in arm(item) if e["status"] == "teacher_turn"}


def terminal(item):
    (e,) = [x for x in arm(item) if x["status"] == "terminal"]
    return e["after"]


def delta(a, b):
    return {k: [a.get(k), b.get(k)] for k in sorted(a.keys() | b.keys()) if a.get(k) != b.get(k)}


def action(e):
    return {k: e[k] for k in ("turn", "sequence", "decision", "plan", "parent", "source", "index", "action")}


def audit_attempts(k, item, stats, statuses, reversals):
    # This fixture has at most one selected step per request, even on MoveTo.
    variant, seed, seat = k
    mode = item["row"]["executor"]
    st = stats[mode]
    seq = arm(item)
    chosen = choices(item)
    st["cases"] += 1
    st["decisions"] += len(chosen)
    assert [e["decision"] for e in chosen] == list(range(len(chosen)))
    assert len(chosen) == item["row"]["coverage"]["decisions"]
    assert not item["row"]["coverage"]["refusals"]
    assert not item["row"]["ttm_detail"]["caps"]
    for e in seq:
        if any(u and u["owner"] != seat and u["production_cost"] != 0 for z in e["units"]
               for u in (z["before"], z["after"])):
            st["audit_events_with_foreign_unit_cost"] += 1
        assert all(not u or u["levied_from"] is None for z in e["units"] for u in (z["before"], z["after"]))
        if e["source"] == "automatic":
            assert e["action"] == {"type": "end_turn"} and e["index"] is None
            st["automatic_end"] += 1
    last = {}
    for t, ev in reports(item).items():
        rec = report(ev)
        assert rec["plans"] == rec["rollbacks"] + rec["commits"]
        if mode != "L":
            assert rec["commits"] == 0
        if rec["native_mismatches"]:
            assert mode == "R" and rec["native_mismatches"] == rec["plans"] == rec["native_refreshes"] == 1
            assert all(s["status"] == "exact" for s in rec["ledger"])
            st["one_plan_one_refresh_mismatch"] += 1
        indexed = [e for e in chosen if e["turn"] == t]
        attempted = {}
        assert len(indexed) == len(rec["attempts"])
        st["plans"] += rec["plans"]
        st["commits"] += rec["commits"]
        st["rollbacks"] += rec["rollbacks"]
        for e, a in zip(indexed, rec["attempts"]):
            sel = a["selection"]
            assert e["action"] == a["action"] and e["refused"] is a["refused"] is False
            assert e["plan"] == e["frame"] + 1 == sel["plan"] and e["parent"] == sel["offset"]
            assert e["index"] == sel["index"] and e["prefix_len"] == sel["prefix_len"]
            assert (e["source"] == "fallback") == sel["synthetic"]
            assert e["status"].startswith("expansion_") == sel["expansion"]
            pair = (e["plan"], e["parent"])
            assert pair not in attempted
            attempted[pair] = e
            assert e["before"]["log"] != e["after"]["log"]
            if e["action"]["type"] == "produce":
                assert e["queues"] == [dict(field=str(e["action"]["city"]), before=[], after=[e["action"]["item"]])]
                st["verified_productions"] += 1
            if e["action"]["type"] == "found_city":
                (birth,) = e["captures"]
                (settler,) = e["units"]
                assert birth["before"] is None and birth["after"] == [seat, None]
                assert settler["field"] == str(e["action"]["unit"]) and settler["after"] is None
                assert settler["before"]["owner"] == seat and int(birth["field"]) < 2**20
                st["verified_foundings"] += 1
            if e["action"]["type"] == "move":
                uid = e["action"]["unit"]
                (z,) = [z for z in e["units"] if z["field"] == str(uid)]
                origin, end = z["before"]["pos"], z["after"]["pos"]
                assert z["after"]["owner"] == seat == z["before"]["owner"]
                assert end == e["action"]["to"] and origin != end
                st["verified_moves"] += 1
                if uid in last and last[uid][0] >= t-1 and last[uid][1:] == (end, origin):
                    reversals.append([*k, t, uid, origin, end])
                    assert mode == "L"
                last[uid] = (t, origin, end)
        stopped = set()
        for s in rec["ledger"]:
            p, i, status = s["plan"], s["offset"], s["status"]
            check_no_private_keys(s["action"])
            statuses[mode][status] += 1
            e = attempted.pop((p, i), None)
            assert (e is None) == (status in UNATTEMPTED)
            if mode != "L" and p in stopped and status != "synthetic":
                assert e is None and status in {"cancelled", "advanced"}
                st["unexecuted_after_stop"] += 1
            if status in STOP:
                stopped.add(p)
            if e is None:
                continue
            if status == "arrival":
                assert e["status"] == "expansion_applied" and dict(e["action"], type="move_to") == s["action"]
            else:
                assert s["action"] == e["action"]
            assert (status == "synthetic") == (e["source"] == "fallback")
            if status in {"synthetic", "unit_changed", "closing_player_changed"}:
                assert e["action"]["type"] == "end_turn"
            if status == "unit_changed":
                (u,) = [z for z in e["units"] if z["field"] == "4"]
                assert (u["before"]["hp"], u["after"]["hp"]) == (100, 70)
                assert u["before"]["owner"] == seat and u["before"]["pos"] == [19, 9]
        assert not attempted


def compare(k, historical, release, paths):
    prev, now = comparable(historical, release)
    if prev == now:
        return None
    assert now["row"]["executor"] in ("R", "V")
    first = next(i for i, (x, y) in enumerate(zip_longest(prev["events"], now["events"])) if x != y)
    before, after = prev["events"][first], now["events"][first]
    assert before["arm"] == after["arm"] != "N" and before["before"] == after["before"]
    assert before["sequence"] == after["sequence"] and before["turn"] == after["turn"]
    frozen = dict(case=list(k), row_fields=sorted(delta(prev["row"], now["row"])),
                  first_changed_event=first, old_sha256=digest(prev), new_sha256=digest(now))
    assert set(frozen["row_fields"]) <= {"coverage", "ttm_detail"}
    old_sel, new_sel = choices(prev), choices(release)
    assert len(old_sel) == len(new_sel)
    changed = [(x, y) for x, y in zip(old_sel, new_sel)
               if (x["turn"], x["source"], x["action"], x["index"]) !=
                  (y["turn"], y["source"], y["action"], y["index"])]
    terminal_diff = sorted(delta(terminal(prev), terminal(now)))
    earlier, later = reports(prev), reports(now)
    changes = []
    for t in (1, 2, 3):
        a, b = report(earlier[t]), report(later[t])
        if a == b:
            continue
        changed_metrics = delta(a, b)
        ledgers = changed_metrics.pop("ledger", None)
        changed_metrics.pop("movements", None)
        changed_metrics.pop("attempts", None)
        info = dict(turn=t, sequence=[earlier[t]["sequence"], later[t]["sequence"]],
                    metrics=changed_metrics, native_refreshes=b["native_refreshes"])
        if ledgers:
            info.update(old_ledger=ledgers[0], new_ledger=ledgers[1])
        else:
            info.update(matching_ledger=b["ledger"])
        if b.get("native_mismatches"):
            assert a["commits"] == b["rollbacks"] == 1 and a["rollbacks"] == b["commits"] == 0
        changes.append(info)
    witness = dict(history=frozen, files=paths, first_turn=after["turn"], first_arm_sequence=after["sequence"],
                   first_event_status=after["status"], changed_decisions=[y["decision"] for _, y in changed],
                   turns=changes, terminal_changed_fields=terminal_diff, old_terminal=terminal(prev),
                   new_terminal=terminal(now), coverage=delta(prev["row"]["coverage"], now["row"]["coverage"]),
                   detail_fields=sorted(delta(prev["row"]["ttm_detail"], now["row"]["ttm_detail"])))
    if not changed:
        # All actual orders, automatic steps, batches and states match, including their order.
        def executed(item):
            return [e for e in arm(item) if e["status"] != "teacher_turn"]
        assert executed(prev) == executed(now) and not terminal_diff
        assert all(earlier[t]["before"] == later[t]["before"] for t in earlier)
        assert after["status"] == "teacher_turn"
        if report(after).get("native_mismatches"):
            category = "R checkpoint only"
        else:
            assert report(after)["ledger"][-1]["status"] in ("unit_changed", "closing_player_changed")
            category = "V end verification only"
    else:
        old_choice, new_choice = changed[0]
        assert old_choice["before"] == new_choice["before"]
        offered = menu(new_choice)
        assert offered[old_choice["index"]] == old_choice["action"]
        assert old_choice["prefix_len"] == len(offered)
        witness["changed_orders"] = [{"old": action(x), "new": action(y)} for x, y in changed]
        witness["first_changed_choice"] = dict(old=action(old_choice), new=action(new_choice),
              before=new_choice["before"], prefix_len=len(offered), release_menu_sha256=digest(offered))
        if after["status"] == "teacher_turn":
            assert report(after)["native_mismatches"] == 1 and after["turn"] == 2
            assert [y["decision"] for _, y in changed] == [7]
            assert old_choice["action"] == dict(type="move", unit=4, to=[19, 11])
            assert new_choice["action"] == dict(type="move", unit=4, to=[18, 10])
            assert terminal_diff == ["game", "log", "visible"]
            assert len(offered) == 11 and (old_choice["index"], new_choice["index"]) == (5, 2)
            assert old_sel[5]["action"] == dict(type="move", unit=4, to=[19, 10])
            assert old_sel[5]["units"][0]["before"]["pos"] == [19, 9]
            category = "R checkpoint then changed destination"
        else:
            assert after["action"] == dict(type="produce", city=5, item={"unit": "scout"})
            assert old_choice["action"] == dict(type="move", unit=2, to=[13, 5])
            assert after["decision"] == 6 and after["plan"] == 2
            assert arm(now)[8] == arm(prev)[8] and arm(now)[8]["action"] == dict(type="move", unit=2, to=[14, 5])
            assert len(offered) == 9 and (old_choice["index"], new_choice["index"]) == (1, 5)
            assert old_sel[5]["units"][0]["before"]["pos"] == [15, 5]
            witness["sighting_trigger"] = action(old_sel[5])
            assert report(earlier[2])["ledger"][1]["status"] == "exact"
            assert report(later[2])["ledger"][1]["status"] == "sighting"
            assert all(s["status"] == "cancelled" for s in report(later[2])["ledger"][2:] if s["plan"] == 1)
            if after["arm"] == "R":
                assert terminal_diff == ["log"] and [y["decision"] for _, y in changed] == [6, 7]
                assert old_sel[7]["action"] == new_choice["action"] and new_sel[7]["action"] == old_choice["action"]
                assert all(set(delta(x["after"], y["after"])) == {"log"}
                           for x, y in zip(arm(prev)[10:], arm(now)[10:]))
                category = "R sighting then reordered actions"
            else:
                assert terminal_diff == ["game", "log", "visible"]
                assert old_sel[8]["action"] == new_choice["action"] and old_sel[8]["turn"] == 3
                assert old_sel[7]["action"] == new_sel[10]["action"] == {"type": "end_turn"}
                assert new_sel[7]["action"] == old_choice["action"]
                assert report(later[3])["ledger"][-1]["status"] == "closing_player_changed"
                category = "V sighting then earlier production"
    witness["category"] = category
    return witness


def frame_counts(cases):
    # Classify first interruptions within plans, separate from the status of their tails.
    table = defaultdict(Counter)
    for item in cases.values():
        mode = item["row"]["executor"]
        if mode == "L":
            continue
        for ev in reports(item).values():
            rec = report(ev)
            for p in range(1, rec["plans"] + 1):
                req = [s for s in rec["ledger"] if s["plan"] == p and s["status"] != "synthetic"]
                failure = next((s["status"] for s in req if s["status"] != "exact"), None)
                if failure:
                    assert failure in STOP | {"advanced"}
                    reason = failure
                elif rec.get("native_mismatches"):
                    reason = "native_mismatch"
                elif rec["commits"]:
                    reason = "commit"
                else:
                    assert mode == "V" and rec["bindings"] == 1
                    assert any(s["action"]["type"] == "found_city" for s in req)
                    reason = "all_exact_with_city_binding"
                table[mode][reason] += 1
    return table


def cross_checks(old, new, iv):
    fresh_diffs = {}
    for name, cases in [("historical", old), ("release", new)]:
        fresh_diffs[name] = []
        for v, seed, seat in sorted(cases):
            if v.endswith("-fresh"):
                control = v.replace("-fresh", "-checkpoint")
                if arm(cases[v, seed, seat]) != arm(cases[control, seed, seat]):
                    fresh_diffs[name].append([v, seed, seat])
    assert fresh_diffs == {"historical": [["M-R-2-fresh", 100139, 1]], "release": []}
    fresh_key = ("M-R-2-fresh", 100139, 1)
    for v in ["M-R-0-checkpoint", "M-R-1-checkpoint", "M-R-2-checkpoint"]:
        idx = (v, 100139, 1)
        assert arm(new[idx]) == arm(new[fresh_key])
        assert arm(old[idx])[:13] == arm(old[fresh_key])[:13]
        assert choices(old[idx])[7]["before"] == choices(old[fresh_key])[7]["before"]
        assert choices(old[fresh_key])[7]["action"] == choices(new[idx])[7]["action"]
    assert iv["scope"] == "engineering" and iv["promotion"] == "HOLD" and iv["cases"] == 36
    assert iv["extra_plans"] == len(iv["records"]) == 30
    assert sum(x["recovered"] for x in iv["records"]) == iv["recovered"] == 24
    sightings = []
    for rec in iv["records"]:
        k = (rec["variant"], rec["seed"], rec["seat"])
        turn = report(reports(new[k])[rec["turn"]])
        assert rec["initial"] == [s for s in turn["ledger"] if s["plan"] == 1 and s["status"] != "synthetic"]
        if not any(s["status"] == "sighting" for s in rec["initial"]):
            continue
        selected = choices(new[k])[6]
        assert rec["selection"]["before"] == selected["before"] and rec["selection"]["menu"] == menu(selected)
        assert rec["selection"]["decision"] == 6 and rec["selection"]["index"] == selected["index"] == 5
        assert rec["selection"]["action"] == selected["action"] and rec["recovered"]
        assert rec["proposal"] == [s for s in turn["ledger"] if s["plan"] == 2]
        assert rec["peer"]["relation"] == "same_choice"
        assert rec["legacy"]["relation"] == rec["zero"]["relation"] == "unmatched"
        assert rec["legacy"]["first"] == rec["zero"]["first"] == 3
        sightings.append(list(k))
    # Compare the entire selected-event stream except the R/V label itself.
    assert len(sightings) == 6
    assert len({digest([dict(e, arm=None) for e in choices(new[tuple(k)])]) for k in sightings}) == 1
    return dict(fresh_vs_two_checkpoint_changed_arm_traces=fresh_diffs,
                sighting_records=sightings, peer_same_choice=len(sightings),
                legacy_and_zero_first_unmatched_decision=3)


def main():
    assert file_sha(FROZEN) == "53ab231223f7acfbd8d7ca2f8675d8bd36a9555c5e150c0a9c914951ad7a12a9"
    audit = read(NEW / "coordinator-audit.json")
    iv = read(ROOT / "interventions.json")
    assert file_sha(NEW / "coordinator-audit.json") == iv["audit_sha256"]
    assert (ROOT / "integration").read_text().strip() == audit["release"]["repo_commit"] == HEAD
    assert audit["confirmation"] == "HOLD"
    old, design0, files0, bounds0 = load_panel(OLD, BASE, "debug")
    new, design1, files1, bounds1 = load_panel(NEW, HEAD, "release")
    assert design0 == design1 and old.keys() == new.keys()
    assert all(v == bounds1["totals"][k] for k, v in audit["report"]["counters"].items())
    assert file_sha(NEW / "resume.jsonl") == bounds1["fixtures_sha256"]
    assert file_sha(NEW / "executor/bounds.json") in (ROOT / "projection.log").read_text()
    panel_hashes = {label: digest([cases[k] for k in sorted(cases)]) for label, cases in [("old", old), ("new", new)]}
    assert panel_hashes["new"] == audit["report"]["gameplay_and_reports_sha256"]
    witnesses, same, reversals = [], [], []
    stats, statuses = defaultdict(Counter), defaultdict(Counter)
    for k in sorted(new):
        audit_attempts(k, new[k], stats, statuses, reversals)
        w = compare(k, old[k], new[k], [files0[k], files1[k]])
        if w:
            witnesses.append(w)
        else:
            same.append(list(k))
    # Full equality checks both hashes, the first differing index and all changed row fields.
    assert [w["history"] for w in witnesses] == sorted(audit["report"]["review_deltas"], key=lambda d: d["case"])
    classes = Counter(w["category"] for w in witnesses)
    # Quantify cross-design effects, including the distinction between N-vs-M and historical equality.
    kept = ("decisions", "applied_non_end", "teacher_score", "native_matches", "refusals")
    invariant_totals = {k: bounds1["totals"][k] for k in kept}
    assert invariant_totals == {k: bounds0["totals"][k] for k in kept}
    assert invariant_totals["native_matches"] == sum(v["row"]["native"] == v["row"]["ttm"] for v in new.values())
    assert sum(len(choices(v)) for v in new.values()) == invariant_totals["decisions"]
    sighting_cancels = sum(s["status"] == "cancelled"
                          for w in witnesses if "sighting_trigger" in w
                          for s in w["turns"][0]["new_ledger"] if s["plan"] == 1)
    assert sighting_cancels == bounds1["totals"]["cancelled"] - bounds0["totals"]["cancelled"]
    assert len(reversals) == 1 and reversals[0][0] == "M-L-0-legacy"
    print(json.dumps(dict(analysis="Task 28 closed engineering only", builds=dict(debug=BASE, release=HEAD), pin=PIN,
              frozen_auditor_sha256=file_sha(FROZEN), coordinator_sha256=iv["audit_sha256"],
              panel_sha256=panel_hashes, events=[bounds0["events"], bounds1["events"]],
              cases=len(new), matched_review_deltas=len(witnesses), categories=classes,
              first_non_exact_or_frame_outcome=dict(old=frame_counts(old), new=frame_counts(new)),
              observed_immediate_reversals=reversals, release_checks=stats, release_dispositions=statuses,
              counts_changed_without_timing=delta(clean(bounds0["totals"]), clean(bounds1["totals"])),
              controls=cross_checks(old, new, iv), unchanged=same, differences=witnesses,
              invariant_totals=invariant_totals, sighting_cancellations=sighting_cancels),
              indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
