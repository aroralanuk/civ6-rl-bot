"""Archived short U receipts and invented attempts. No game construction."""
from copy import deepcopy
import gzip

import pytest

from scripts.av2 import boundary, interventions, replay_receipts as rr, replay_variants as rv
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


def _last_replay(order, *, fallback=False, refused=False):
    # Seat zero passed. Seat one either wins in place or wraps at the turn cap.
    end = dict(type="end_turn")

    def state(*actions):
        log = [[0, end]] + [[1, a] for a in actions]
        n = len(log)
        return dict(game=f"fnv1a64:{n:016x}", log_len=n, visible=f"{n:064x}",
                    log=boundary.log_after("fnv1a64:0000000000000000", log),
                    notes="1"*64, without_notes="2"*64, fog_memory="3"*64)

    requests = [dict(requested=order, attempts=[dict(action=order, error=None)], reason="exact", movement=None)]
    if refused:
        requests.append(dict(requested=end, attempts=[dict(action=end, error="resolve city first")],
                             reason="exact", movement=None))
    history = dict(turn=1, seat=1, orders=len(requests), produced=[], refused=[end] if refused else [])
    batch = dict(before=state(), proposal=state(*(r["requested"] for r in requests)), after_ai=state(order),
                 after=state(order, end) if fallback else state(order), fallback=fallback,
                 requests=requests, history=history)
    cov = dict(requested={r["requested"]["type"]: 1 for r in requests}, covered={order["type"]: 1},
               refusals=[[1, end]] if refused else [], decisions=len(requests), turns=1,
               produce={}, move_to_progress=0, capture_fallbacks=0)
    counts = dict.fromkeys(rr.OBSERVER, 0)
    counts.update(ai_turns=2, judge_batches=2, successful_orders=2 + int(fallback), ai_fallbacks=int(fallback),
                  teacher_uses_player_observation=1, replay_requested=len(requests), replay_applied=1,
                  replay_refusals=int(refused), replay_skips=0)
    detail = dict(id="U", end_cause="turn_cap" if fallback else "finished", turns=1, counters=counts,
                  branching=[], caps=0, replans=0, overflows=0)
    return dict(variant="U-site", executor="U", key=dict(seat=1, fog_honest=True, max_turns=1),
                ttm=dict(turn=2 if fallback else 1), ttm_detail=detail, coverage=cov, batches=[batch])


def test_replay_can_finish_without_an_explicit_end_turn(variants):
    check(_last_replay(dict(type="attack", unit=3, target=[2, 1])), variants)
    check(_last_replay(dict(type="fortify", unit=3), fallback=True), variants)


@pytest.mark.parametrize("fallback", [False, True], ids=["terminal", "fallback"])
def test_replay_cannot_finish_after_a_refused_end_turn(variants, fallback):
    row = _last_replay(dict(type="fortify", unit=3), fallback=fallback, refused=True)
    with pytest.raises(ValueError, match="refused EndTurn"):
        check(row, variants)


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


@pytest.fixture(scope="module")
def pairs():
    # The unmodified release log from the closed replay-pairs-3bc1c7e34421 bundle.
    from hashlib import sha256
    from scripts.av2.causes import decode

    data = gzip.decompress((ROOT / "tests/fixtures/av2_replay_pairs.txt.gz").read_bytes())
    assert sha256(data).hexdigest() == "ee198a687409d42f4061a45e6e52acd2fa948f15d9e6fc9f5ce34a604bb37912"
    prefix = "av2_replay_pairs case "
    return [decode(line[len(prefix):]) for line in data.decode().splitlines() if line.startswith(prefix)]


def test_reconcile_the_two_independent_arms_and_random_streams(pairs, variants):
    assert len(pairs) == 10 and sum(len(r["events"]) for r in pairs) == 140
    assert {r["row"]["key"]["opp"] for r in pairs} == {"Random", "Basic"}
    for pair in pairs:
        row = pair["row"]
        rr.validate_pair(row, variants[row["variant"]], pair["events"])


@pytest.mark.parametrize("fault", [
    "batch", "opponent", "duplicate_end", "missing_end", "unseen", "stale",
    "altered_ledger", "seat", "issuer", "terminal_seat", "source", "terminal",
    "intervention", "shorter", "judge", "notes", "key", "prior", "unknown",
    "native_only", "replay_only", "refused", "phantom", "detached",
])
def test_reject_cross_arm_or_disconnected_evidence(pairs, variants, fault):
    pair = deepcopy(pairs[0])
    row, events = pair["row"], pair["events"]
    n, u = events[:7], events[7:]
    b = u[0]["resources"][0]["after"]
    if fault == "batch":
        b["after"]["visible"] = b["before"]["visible"]
    elif fault == "opponent":
        u[1]["after"] = u[1]["before"]
    elif fault == "duplicate_end":
        events.append(events[-1])
    elif fault == "missing_end":
        events.pop()
    elif fault == "unseen":
        u[0]["origin"] = "reconstructed"
    elif fault == "stale":
        u[0]["resources"][0]["before"] = b["before"]
    elif fault == "altered_ledger":
        b["history"]["orders"] += 1
    elif fault == "seat":
        n[1]["seat"] = 0
    elif fault == "issuer":
        u[1]["seat"] = 0
    elif fault == "terminal_seat":
        u[-1]["seat"] = 1
    elif fault == "source":
        u[2]["source"] = "boundary"
    elif fault == "terminal":
        u[-1]["after"]["log"] = u[0]["before"]["log"]
    elif fault == "intervention":
        u[1]["resources"] = u[0]["resources"]
    elif fault == "shorter":
        del events[0]
    elif fault == "judge":
        row["native_detail"]["counters"]["judge_batches"] -= 1
    elif fault == "notes":
        n[-1]["status"] = "notes_drift"
    elif fault == "key":
        u[-1]["key"]["replicate"] = 4
    elif fault == "prior":
        u[0]["before"] = n[1]["before"]
    elif fault == "unknown":
        u[0]["resources"].append(dict(field="invented", before=None, after=1))
    elif fault == "native_only":
        del events[7:]
    elif fault == "replay_only":
        del events[:7]
    elif fault == "refused":
        u[2]["refused"] = False
    elif fault == "phantom":
        n[-1]["after"]["game"] = n[0]["before"]["game"]
    elif fault == "detached":
        u[0]["resources"] = []
    with pytest.raises(ValueError):
        rr.validate_pair(row, variants["U"], events)


def test_expansion_cannot_retry_a_refused_step_in_the_same_turn(panels, variants):
    row = deepcopy(panels["U-no-endpoints", 0])
    b = row["batches"][0]
    req = b["requests"][2]
    action = req["attempts"][0]["action"]
    # A refused direct step in the same seat-turn masks that tuple for
    # expansion. The replay history and totals alone still balance.
    b["requests"].insert(2, dict(requested=action, reason="exact", movement=None,
                                 attempts=[dict(action=action, error="blocked")]))
    b["history"]["orders"] += 1
    b["history"]["refused"].append(action)
    b["proposal"]["log_len"] += 1
    row["coverage"]["requested"]["move"] += 1
    row["coverage"]["decisions"] += 1
    row["coverage"]["refusals"] = [[1, action]]
    counts = row["ttm_detail"]["counters"]
    counts["replay_refusals"] += 1
    counts["replay_requested"] += 1
    with pytest.raises(ValueError, match="masked step"):
        check(row, variants)
