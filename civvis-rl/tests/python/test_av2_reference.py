"""Synthetic reference projections. No game, archive or roster required."""
import hashlib
import json
import sys
from copy import deepcopy
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.av2 import baseline, fast, reference
sys.path.pop(0)


def row(variant="E0"):
    u = dict(replay_requested=4, replay_applied=4, replay_skips=0, replay_refusals=0,
             ai_fallbacks=2)
    c = dict(requested=4, exact_applied=4, verified_orders=5, teacher_fallbacks=1,
             ai_fallbacks=1, sentinels=2)
    return dict(key={"seat": 0}, variant=variant, native_detail=dict(
        id="U" if variant == "E0" else "N", counters=u if variant == "E0" else {}),
        ttm_detail=dict(id=variant, counters=c if variant == "E0" else {}),
        coverage=dict(requested={"move": 3, "end_turn": 1}, covered={"move": 3, "end_turn": 1},
                      turns=2))


def events(r, *items):
    return [dict(schema="av2.event/1", key=r["key"], arm=r["variant"], sequence=i,
                 **e) for i, e in enumerate((*items, dict(status="terminal")))]


def fallback(source="fallback"):
    return dict(status="teacher_fallback", action={"type": "end_turn"}, source=source,
                seat=0, refused=False, error=None)


def omitted(*, move=False, error=None, arrived=False, view_error=None):
    action = dict(type="move_to", unit=1, to=[2, 3]) if move else dict(type="fortify", unit=1)
    movement = dict(arrived=arrived, to=[2, 3] if arrived else [1, 3]) if move else None
    real = dict(error=error, movement=movement, before={}, after={})
    probe = dict(real=real, view=dict(real, error=view_error))
    return dict(status="unlisted", action=action, error=error,
                resources=[dict(field="clone_apply", after=probe)])


@pytest.mark.parametrize("source", ["automatic", "fallback"])
def test_teacher_end_and_opponent_fallback_are_separate(source):
    r = row()
    reference.check_case(r, events(r, fallback(source)))


def test_reclassifying_a_requested_end_as_fallback_does_not_preserve_provenance():
    r = row()
    c = r["ttm_detail"]["counters"]
    c.update(requested=3, exact_applied=3, teacher_fallbacks=2)
    r["coverage"].update(requested={"move": 3}, covered={"move": 3})
    r["native_detail"]["counters"]["ai_fallbacks"] = 3
    with pytest.raises(ValueError, match="replay_requested"):
        reference.check_case(r, events(r, fallback(), fallback()))


@pytest.mark.parametrize("field,value", [
    ("replay_requested", 5), ("replay_applied", 3), ("replay_applied", 4.0),
    ("replay_skips", 1), ("replay_refusals", False), ("ai_fallbacks", 1),
])
def test_u_counters_are_mandatory(field, value):
    for missing in (False, True):
        r = row()
        counts = r["native_detail"]["counters"]
        if missing:
            del counts[field]
        else:
            counts[field] = value
        with pytest.raises(ValueError, match=field):
            reference.check_case(r, events(r, fallback()))


@pytest.mark.parametrize("change", ["witness", "type", "covered", "sentinel", "verified",
                                    "float", "boolean", "negative"])
def test_inconsistent_e0_evidence(change):
    r, f = row(), fallback()
    if change == "type":
        f["action"]["type"] = "move"
    if change == "covered":
        r["coverage"]["covered"] = {"move": 4}
    if change == "float":
        r["coverage"]["requested"]["move"] = 3.0
    if change == "boolean":
        r["coverage"]["covered"]["end_turn"] = True
    if change == "negative":
        for k in ("requested", "covered"):
            r["coverage"][k].update(move=5, end_turn=-1)
    if change in ("sentinel", "verified"):
        del r["ttm_detail"]["counters"][{"sentinel": "sentinels", "verified": "verified_orders"}[change]]
    with pytest.raises(ValueError):
        reference.check_case(r, events(r) if change == "witness" else events(r, f))


def mixed_case():
    r = row("F-exact")
    r["ttm_detail"]["counters"].update(unlisted=10, unlisted_executable=4,
                                      unlisted_short=5, unlisted_refused=1)
    return r, [omitted(move=True, arrived=True, view_error="no view path"),
               omitted(move=True), omitted(error="blocked")]


def test_one_real_witness_per_present_class_even_if_view_disagrees():
    r, evidence = mixed_case()
    z = reference.check_case(r, events(r, *evidence))
    assert z["first_unlisted_witnesses"] == 3
    assert z["first_unlisted_real_apply_ok"] == z["first_unlisted_view_apply_ok"] == 2
    evidence[2] = omitted(move=True, error="blocked")
    reference.check_case(r, events(r, *evidence))
    evidence[0] = omitted()
    reference.check_case(r, events(r, *evidence))


@pytest.mark.parametrize("index", range(3))
def test_missing_duplicate_or_relabelled_class(index):
    r, evidence = mixed_case()
    for replacement in ([], [evidence[index]] * 2, [evidence[(index + 1) % 3]]):
        altered = evidence[:index] + replacement + evidence[index + 1:]
        with pytest.raises(ValueError, match="unlisted"):
            reference.check_case(r, events(r, *altered))


@pytest.mark.parametrize("bad", ["negative", "total", "moved", "wrong_type", "refusal",
                                 "ambiguous", "conflict", "unexpected"])
def test_invalid_counter_or_clone_evidence(bad):
    r, evidence = mixed_case()
    c = r["ttm_detail"]["counters"]
    resources = evidence[0]["resources"]
    probe = resources[0]["after"]["real"]
    if bad == "negative":
        c.update(unlisted=4, unlisted_short=-1)
    elif bad == "total":
        c["unlisted"] += 1
    elif bad == "moved":
        probe["movement"]["to"] = [0, 1]
    elif bad == "wrong_type":
        evidence[0]["action"]["type"] = "fortify"
    elif bad == "refusal":
        evidence[2]["resources"][0]["after"]["real"]["after"] = {"changed": 1}
    elif bad == "ambiguous":
        resources.append(deepcopy(resources[0]))
    elif bad == "conflict":
        evidence[0]["error"] = "blocked"
    else:
        c.update(unlisted=9, unlisted_refused=0)
    with pytest.raises(ValueError):
        reference.check_case(r, events(r, *evidence))


def test_ai_divergence_uses_batch_relative_successful_log_offset():
    event = dict(source="ai_log", status="first_log_difference", order_offset=0, resources=[
        dict(field="state", before={"log_len": 71}, after={"log_len": 76}),
        dict(field="common_prefix", before=73, after=73)])
    # The frozen producer left the offset at zero even after two identical entries.
    assert reference.ai_log_offset(event) == 2
    with pytest.raises(ValueError, match="AI offset"):
        reference.ai_log_offset(event, legacy=False)
    event["order_offset"] = 2
    assert reference.ai_log_offset(event, legacy=False) == 2
    for aligned in (70, 76):
        event["resources"][1].update(before=aligned, after=aligned)
        with pytest.raises(ValueError):
            reference.ai_log_offset(event)


def test_updated_probe_must_start_from_a_single_decision_view():
    r, evidence = mixed_case()
    for e in evidence:
        for probe in e["resources"][0]["after"].values():
            probe["before"] = probe["after"] = {"visible": "same"}
    reference.check_case(r, events(r, *evidence), legacy=False)
    evidence[0]["resources"][0]["after"]["view"]["before"]["visible"] = "twice"
    reference.check_case(r, events(r, *evidence), legacy=True)
    with pytest.raises(ValueError, match="decision view"):
        reference.check_case(r, events(r, *evidence), legacy=False)


def test_signed_suite_includes_the_reference_audit():
    checks, _ = fast.plan(dict(schema="av2.fast/1", accepted=[26], task=28), False)
    assert [cmd for task, cmd in checks if task == 26] == [
        fast.rust_test("reference"), fast.python_test("reference"), fast.python_test("boundary"),
        fast.python_test("reference_effects")]


def test_complete_projection_checks_both_streams_and_cell_totals(tmp_path):
    d = tmp_path / "reference"
    d.mkdir()
    pairs, first = d / "pairs.jsonl", d / "first.jsonl"
    variants = {}
    with pairs.open("w") as p, first.open("w") as f:
        settings = {"reference_diagnostics": 2}
        specs = {}
        for name in reference.VARIANTS:
            raw = json.dumps(dict(design=dict(variant=name, settings=settings))).encode()
            run = hashlib.sha256(raw).hexdigest()
            (d / run).mkdir()
            (d / run / "run.json").write_bytes(raw)
            specs[run] = name
        for run, name in sorted(specs.items()):
            cell = dict(cases=100, first_unlisted_witnesses=0)
            variants[name] = dict(run_sha256=run, settings=settings, modes=dict(fog=cell, full=cell.copy()))
            for seed in range(10000, 10050):
                for fog in (False, True):
                    for seat in (0, 1):
                        r = row(name)
                        r["key"] = dict(study="C", seed=seed, seat=seat, fog_honest=fog,
                                        max_turns=250, opp="Basic", free_cities="Basic",
                                        replicate=0, opponent_seed_salt=0)
                        r.update(schema="av2.outcome/1", run_sha256=run)
                        print(json.dumps(r), file=p)
                        extra = [dict(fallback(), seat=seat)] if name == "E0" else []
                        for event in events(r, *extra):
                            print(json.dumps(event), file=f)
    meta = dict(schema="task26.reference-capabilities/1", variants=variants, pin=baseline.custody.PIN,
                constructors=3600, sha256={x.name: baseline.file_hash(x) for x in (pairs, first)})
    report = d / "capabilities.json"
    report.write_text(json.dumps(meta))
    result = reference.audit(tmp_path)
    assert result["cases"] == 1800 and result["scripted"] == 200
    variants["E0"]["settings"] = {}
    report.write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="design"):
        reference.audit(tmp_path)
    variants["E0"]["settings"] = settings
    variants["E0"]["modes"]["fog"]["first_unlisted_witnesses"] = 1
    report.write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="first_unlisted_witnesses"):
        reference.audit(tmp_path)
    variants["E0"]["modes"]["fog"]["first_unlisted_witnesses"] = 0
    report.write_text(json.dumps(meta))
    first.write_bytes(b"")
    with pytest.raises(ValueError, match="digest"):
        reference.audit(tmp_path)
    meta["sha256"][first.name] = baseline.file_hash(first)
    report.write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="witness"):
        reference.audit(tmp_path)
