"""Archived short U receipts and invented attempts. No game construction."""
from copy import deepcopy
import gzip

import pytest

from scripts.av2 import interventions, replay_receipts as rr, replay_variants as rv
from scripts.av2.causes import ROOT


@pytest.fixture(scope="module")
def panels():
    rows = rv.parse(gzip.decompress((ROOT / "tests/fixtures/av2_replay_variants.txt.gz").read_bytes()).decode())
    return {(r["variant"], r["key"]["seat"]): r for r in rows}


@pytest.fixture(scope="module")
def variants():
    return interventions.contrast_plan()["variants"]


def check(row, variants):
    rr.validate(row, variants[row["variant"]], iter(row["batches"]))


def test_every_archived_request_and_attempt(panels, variants):
    assert len(panels) == 40
    saved = deepcopy(panels)
    for row in panels.values():
        check(row, variants)
    assert panels == saved


@pytest.mark.parametrize("key", ["decisions", "capture_fallbacks", "turns", "covered",
                                 "requested", "refusals", "produce", "move_to_progress"])
def test_cannot_inflate_coverage(panels, variants, key):
    row = deepcopy(panels["U-no-endpoints", 0])
    c = row["coverage"]
    if isinstance(c[key], dict):
        c[key][next(iter(c[key]))] += 1
    elif isinstance(c[key], list):
        c[key].append([1, {"type": "end_turn"}])
    else:
        c[key] += 1
    with pytest.raises(ValueError):
        check(row, variants)


@pytest.mark.parametrize("key", [
    "replay_requested", "replay_applied", "replay_refusals", "replay_skips",
    "teacher_uses_player_observation", "direct_short", "expanded_requests", "expanded_steps",
    "expanded_arrivals", "expansion.arrived", "expansion.no_progress", "skip.family",
    "substitutions", "applied_substitutions", "unknown", "successful_orders", "judge_batches",
])
def test_cannot_inflate_cost_or_treatment_counters(panels, variants, key):
    row = deepcopy(panels["U-no-endpoints", 0])
    counts = row["ttm_detail"]["counters"]
    counts[key] = 0 if key == "successful_orders" else counts.get(key, 0) + 1
    with pytest.raises(ValueError):
        check(row, variants)


@pytest.mark.parametrize("fault", [
    "off_path", "refused", "other_unit", "other_kind", "wrong_action", "invented_step",
    "no_movement", "false_arrival", "false_advance", "wrong_endpoint", "starting_at_end",
    "bool_coordinate", "bad_progress", "no_target", "invented_expansion", "bool_issuer",
    "invented_error", "false_fallback", "log_prefix", "wrong_proposal", "after_ai",
    "unlogged", "missing_history", "city", "lost_batch", "duplicate_turn", "lost_request",
    "no_suffix", "unknown_kind", "unregistered", "early_end", "zero_credits",
])
def test_inconsistent_per_order_evidence(panels, variants, fault):
    row = deepcopy(panels["U-no-endpoints", 0])
    b = row["batches"][0]
    m = b["requests"][2]
    s = m["attempts"][0]
    if fault == "off_path":
        s["action"]["to"] = [17, 5]
    elif fault == "refused":
        s["error"] = "denied"
    elif fault == "other_unit":
        s["action"]["unit"] += 1
    elif fault == "other_kind":
        s["action"]["type"] = "move_to"
    elif fault == "wrong_action":
        b["requests"][0]["attempts"][0]["action"]["tech"] = "writing"
    elif fault == "invented_step":
        m["attempts"].append(deepcopy(s))
    elif fault == "no_movement":
        m["movement"] = None
    elif fault == "false_arrival":
        m["movement"]["arrived"] = False
    elif fault == "false_advance":
        m["movement"]["advanced"] = 1
    elif fault == "wrong_endpoint":
        m["movement"]["to"] = [15, 5]
    elif fault == "starting_at_end":
        m["movement"]["from"] = m["movement"]["to"]
    elif fault == "bool_coordinate":
        s["action"]["to"][0] = True
    elif fault == "bad_progress":
        m["movement"]["moved"] = False
    elif fault == "no_target":
        del m["requested"]["to"]
    elif fault == "invented_expansion":
        m["reason"] = "out_of_moves"
    elif fault == "bool_issuer":
        b["history"]["seat"] = False
    elif fault == "invented_error":
        s["error"] = False
    elif fault == "false_fallback":
        b["fallback"] = True
    elif fault == "log_prefix":
        b["before"]["log_len"] += 1
    elif fault == "wrong_proposal":
        b["proposal"]["log_len"] -= 1
    elif fault == "after_ai":
        b["after_ai"]["game"] = b["before"]["game"]
    elif fault == "unlogged":
        b["after_ai"]["log"] = b["proposal"]["log"]
    elif fault == "missing_history":
        del b["history"]["refused"]
    elif fault == "city":
        row["batches"][1]["history"]["produced"] = []
    elif fault == "lost_batch":
        row["batches"].pop()
    elif fault == "duplicate_turn":
        row["batches"][1]["history"]["turn"] = 1
    elif fault == "lost_request":
        b["requests"].pop(0)
    elif fault == "no_suffix":
        b["after_ai"]["log_len"] = 0
    elif fault == "unknown_kind":
        b["requests"][0]["requested"]["type"] = "future"
    elif fault == "unregistered":
        row["variant"] = "U"
    elif fault == "early_end":
        b["requests"].reverse()
    elif fault == "zero_credits":
        row["coverage"]["covered"]["move_to"] = True
    with pytest.raises(ValueError):
        check(row, variants)


def test_same_skips_wrong_family_and_skip_reason(panels, variants):
    for fault in ("family", "reason", "advanced", "attempt"):
        row = deepcopy(panels["U-without-Q", 0])
        r = next(r for b in row["batches"] for r in b["requests"] if r["reason"] == "family")
        if fault == "family":
            row["variant"] = "U-without-P"
        elif fault == "attempt":
            r["attempts"] = [dict(action=r["requested"], error=None)]
        else:
            c = row["ttm_detail"]["counters"]
            r["reason"] = "item_absent" if fault == "reason" else "advanced"
            c["skip." + r["reason"]] = c.pop("skip.family")
        with pytest.raises(ValueError):
            check(row, variants)


def test_registered_treatment_is_not_an_assertion_by_the_caller(panels, variants):
    row = deepcopy(panels["U-no-endpoints", 0])
    row["variant"] = "U-without-Q"
    with pytest.raises(ValueError):
        rr.validate(row, variants["U-no-endpoints"], row["batches"])


def test_logged_direct_short_still_covered(panels, variants):
    row = deepcopy(panels["U", 0])
    m = row["batches"][0]["requests"][2]["movement"]
    m.update(to=m["from"], advanced=False, arrived=False, moved=False)
    row["coverage"]["move_to_progress"] = 0
    with pytest.raises(ValueError):
        check(row, variants)
    row["ttm_detail"]["counters"]["direct_short"] = 1
    check(row, variants)


@pytest.mark.parametrize("refused", [False, True])
def test_wrapped_steps_and_attempt_accounting(panels, variants, refused):
    row = deepcopy(panels["U-no-endpoints", 0])
    batch = row["batches"][0]
    m = batch["requests"][2]
    m["requested"]["to"] = [1, 0]
    first = m["attempts"][0]
    first["action"]["to"] = [0, 0]
    second = deepcopy(first)
    second["action"]["to"] = [1, 0]
    m["attempts"].append(second)
    m["movement"].update({"from": [27, 0], "to": [1, 0]})
    c = row["ttm_detail"]["counters"]
    batch["history"]["orders"] += 1
    row["coverage"]["decisions"] += 1
    c["expanded_steps"] += 1
    if refused:
        second["error"] = "blocked"
        m["reason"] = "refused"
        m["movement"].update(to=[0, 0], arrived=False)
        batch["history"]["refused"].append(second["action"])
        row["coverage"]["refusals"] = [[1, second["action"]]]
        del row["coverage"]["covered"]["move_to"]
        c["replay_refusals"] = c["expansion.refused"] = 1
        del c["expansion.arrived"]
        c["expanded_arrivals"] = 0
    else:
        for state in (batch["after"], batch["after_ai"]):
            state["log_len"] += 1
        c["replay_applied"] += 1
    check(row, variants)
    first["error"] = "blocked"
    with pytest.raises(ValueError):
        check(row, variants)


@pytest.mark.parametrize("fault", ["city", "tag", "equal", "repair", "formation", "invalid_pos", "credit"])
def test_substitute_sites_are_charged_but_not_covered(panels, variants, fault):
    row = deepcopy(panels["U-substitute", 0])
    b = row["batches"][1]
    req = next(r for r in b["requests"] if r["requested"]["type"] == "produce")
    item = req["requested"]["item"] = dict(district="campus", pos=[2, 1])
    action = req["attempts"][0]["action"]
    action["item"] = dict(item, pos=[3, 1])
    req["reason"] = "first_offered_same_item"
    row["coverage"]["produce"] = {"district:campus": 1}
    del row["coverage"]["covered"]["produce"]
    c = row["ttm_detail"]["counters"]
    c.update(substitutions=1, applied_substitutions=1)
    for state in (b["after"], b["after_ai"]):
        state["log"] = "fnv1a64:9999999999999999"
    check(row, variants)
    if fault == "city":
        action["city"] += 1
        b["history"]["produced"] = [action["city"]]
    elif fault == "tag":
        action["item"]["district"] = "commercial_hub"
    elif fault == "equal":
        action["item"] = item
    elif fault == "repair":
        for obj in [item, action["item"]]:
            obj["repair"] = obj.pop("district")
        row["coverage"]["produce"] = {"repair:campus": 1}
    elif fault == "formation":
        action["item"] = dict(unit="warrior", formation=True)
    elif fault == "invalid_pos":
        action["item"]["pos"] = [28, 0]
    elif fault == "credit":
        row["coverage"]["covered"]["produce"] = 1
    with pytest.raises(ValueError):
        check(row, variants)
