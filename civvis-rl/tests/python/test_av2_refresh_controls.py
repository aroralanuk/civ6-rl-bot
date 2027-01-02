"""Check the closed engineering comparison and in-memory corruptions only."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from scripts.av2 import causes, interventions as iv, refresh_controls as controls


@pytest.fixture(scope="module")
def evidence():
    cases = controls._release()
    return causes.read(controls.REPORT), cases, iv.diagnose(cases)


@pytest.mark.parametrize("source", ["REPORT", "RESERVE", "HISTORIES"])
def test_changed_bytes_fail_before_use(monkeypatch, source):
    original = Path.read_bytes
    target = getattr(controls, source)
    monkeypatch.setattr(Path, "read_bytes", lambda p: original(p) + (b" " if p == target else b""))
    with pytest.raises(ValueError, match="digest"):
        controls.verify()


def test_memory_and_prefix_are_separate_filters():
    audit = controls.verify()
    assert json.loads(json.dumps(audit, allow_nan=False)) == audit
    assert (audit["scope"], audit["promotion"]) == ("engineering", "HOLD")
    assert (audit["cases"], audit["extra_plans"], audit["recovered"]) == (36, 38, 32)
    assert audit["missing_matched_memory"] == dict(extra=13, recovered=11)
    assert audit["same_memory"] == dict(extra=25, recovered=21)
    assert audit["recovered_relations"] == dict(different_from_both=8, same_legacy_different_zero=6,
                                                unmatched_prefix=7)
    assert audit["by_control"] == dict(legacy=dict(different_choice=8, same_choice=7, unmatched=6),
                                       zero=dict(different_choice=14, unmatched=7), peer=dict(same_choice=21))
    assert audit["matched_recoveries"] == 14
    missing = audit["unmatched_memory"]
    assert len(missing) == 13 and sum(r["recovered"] for r in missing) == 11
    assert all(r["reason"] == "missing_fresh_zero" and r["zero"] == f"M-{r['variant'][2]}-0-checkpoint"
               and r["required_zero"] == f"M-{r['variant'][2]}-0-fresh"
               for r in missing)
    expected = {(100123, 0, 1, 2), (100123, 0, 2, 2), (100123, 1, 1, 2),
                (100123, 1, 3, 2), (100139, 0, 1, 2)}
    for mode in "RV":
        extra = {(100123, 1, 1, 3), (100139, 0, 2, 2), (100139, 1, 1, 2)} if mode == "V" else set()
        assert {(r["seed"], r["seat"], r["turn"], r["plan"]) for r in missing
                if r["variant"] == f"M-{mode}-2-fresh"} == expected | extra
    blocked = audit["unmatched_prefix"]
    assert len(blocked) == 11 and sum(r["recovered"] for r in blocked) == 7
    assert all(r["reasons"]["zero"] == "earlier_transition" for r in blocked)
    assert sum("legacy" in r["reasons"] for r in blocked if r["recovered"]) == 6


@pytest.mark.parametrize("damage", ["false_match", "false_exclusion", "integer_flag", "zero", "peer",
                                     "legacy", "fresh_zero", "duplicate", "other_variant", "bad_recovery",
                                     "wrong_key", "duplicate_excluded", "role_omitted",
                                     "wrong_decision", "missing_flag"])
def test_reject_substituted_diagnostic_record(evidence, damage):
    report, cases, diagnosis = evidence
    damaged = deepcopy(diagnosis)
    records = damaged["records"]
    first = records[0]
    fresh = [r for r in records if r["variant"] == "M-R-2-fresh"]
    if damage == "false_match":
        fresh[0]["zero_matched_memory"] = True
    elif damage == "false_exclusion":
        first["zero_matched_memory"] = False
    elif damage == "integer_flag":
        first["zero_matched_memory"] = 1
    elif damage in ("zero", "peer", "legacy"):
        first["controls"][damage] = "M-V-0-checkpoint"
    elif damage == "fresh_zero":
        fresh[0]["controls"]["zero"] = "M-R-0-fresh"
        fresh[0]["zero_matched_memory"] = True
    elif damage == "duplicate":
        records[1] = first
    elif damage == "other_variant":
        fresh[0]["variant"] = "M-R-1-fresh"
    elif damage == "wrong_key":
        fresh[0]["turn"] = 3
    elif damage == "duplicate_excluded":
        fresh[1].update(fresh[0])
    elif damage == "role_omitted":
        del fresh[0]["controls"]["zero"]
    elif damage == "missing_flag":
        del fresh[0]["zero_matched_memory"]
    elif damage == "wrong_decision":
        fresh[0]["selection"]["decision"] += 1
    else:
        fresh[0]["recovered"] = False
        fresh[3]["recovered"] = True
    with pytest.raises(ValueError):
        controls._audit(report, cases, damaged)


@pytest.mark.parametrize("damage", ["duplicate", "variant", "reason", "action", "proposal",
                                     "missing", "promotion", "replans", "wrong_type"])
def test_report_frames_and_counts_must_match_their_source(evidence, damage):
    report, cases, diagnosis = evidence
    damaged = deepcopy(report)
    frames = damaged["menu"]["frames"]
    if damage == "duplicate":
        frames[1] = frames[0]
    elif damage == "variant":
        frames[0]["variant"] = "M-R-2-fresh"
    elif damage == "reason":
        frames[1]["zero"]["reason"] = "state"
    elif damage == "action":
        frames[0]["zero"]["action"] = frames[0]["action"]
    elif damage == "proposal":
        frames[0]["legacy"]["same_proposal"] = True
    elif damage == "missing":
        damaged["menu"]["missing_matched_memory"]["recovered"] -= 1
    elif damage == "promotion":
        damaged["promotion"] = "GO"
    elif damage == "replans":
        damaged["counts"]["dispatcher"]["replans"] += 1
    else:
        frames[0]["seat"] = False
    with pytest.raises(ValueError):
        controls._audit(damaged, cases, diagnosis)
