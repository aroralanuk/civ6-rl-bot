"""Exercise the choice, payment and paired-offer gates without running games."""
from copy import deepcopy
from itertools import product

import pytest

from accord_pairs_cases import TestAccordPairs  # also collect the matched prefix tests
from scripts.av2 import accord
from scripts.av2.causes import compact


def offer():
    return dict(type="propose_deal", player=0, give_gold=0.0, request_gold=0.0, friendship=False,
                open_borders=False, peace=True, alliance=None)


def peace():
    state = dict(next_deal_id=15, at_war=True, peace_until=None, pending_ids=[11])
    deal = dict(id=15, to=0, give_gold=0.0, request_gold=0.0, open_borders=False, friendship=False,
                peace=True, alliance=None, defensive_pact=False, joint_war_target=None, promise=None,
                demand=False, expires=59, **{"from": 1})
    return dict(kind="propose_deal", before=state, after=dict(state, next_deal_id=16, pending_ids=[11, 15]),
                added=deal, duration=8)


def step(action, *, refused=False):
    b = dict(gold=100.0, faith=23.0, turn=51, units=[])
    return dict(before=b, after=deepcopy(b), action=action, refused=refused)


@pytest.mark.parametrize("section,field,value", [
    ("before", "at_war", False), ("after", "at_war", False), ("after", "pending_ids", [15]),
    ("after", "peace_until", 59), ("after", "next_deal_id", 15), ("added", "from", 0),
    ("added", "to", 1), ("added", "id", 17), ("added", "expires", 61),
    ("added", "give_gold", 1.0), ("added", "request_gold", 2.0), ("added", "peace", False),
    ("added", "friendship", True), ("added", "alliance", "economic"), ("added", "promise", "demand"),
    ("added", "joint_war_target", 2), ("added", "open_borders", True), ("added", "defensive_pact", True),
    ("added", "demand", True), ("after", "at_war", 1),
])
def test_offer_stays_pending_during_war(section, field, value):
    proof = peace()
    accord.effect(step(offer()), proof, 1)
    proof[section][field] = value
    with pytest.raises(ValueError):
        accord.effect(step(offer()), proof, 1)


def test_refusal_cannot_create_pending_deal():
    proof = peace()
    trial = step(offer(), refused=True)
    with pytest.raises(ValueError):
        accord.effect(trial, proof, 1)
    proof.update(after=proof["before"], added=None)
    accord.effect(trial, proof, 1)


def test_dedication_consumes_choice_and_keeps_the_others():
    action = dict(type="choose_dedication", dedication="free_inquiry")
    before = dict(dedications=["exodus"], dedication_choices=1)
    proof = dict(kind=action["type"], before=before, after=dict(dedications=["exodus", "free_inquiry"],
                                                                dedication_choices=0))
    accord.effect(step(action), proof, 1)
    for bad in (before, dict(proof["after"], dedications=["free_inquiry"]),
                dict(proof["after"], dedication_choices=1)):
        with pytest.raises(ValueError):
            accord.effect(step(action), dict(proof, after=bad), 1)


def test_queue_front_is_an_effect_of_the_selected_city():
    a = dict(type="produce", item={"unit": "scout"}, city=5)
    proof = dict(kind="produce", city=5, before=None, after=a["item"])
    accord.effect(step(a), proof, 1)
    for bad in (dict(proof, city=6), dict(proof, after={"unit": "warrior"}), None):
        with pytest.raises(ValueError):
            accord.effect(step(a), bad, 1)


@pytest.mark.parametrize("birth", [False, True])
def test_pantheon_records_a_free_unit_only_if_it_appears(birth):
    a = dict(type="choose_pantheon", belief="fertility_rites")
    trial = step(a)
    unit = dict(id=8, kind="builder", owner=1, pos=[3, 5])
    proof = dict(kind=a["type"], before=dict(faith=23.0, pantheon=None), cost=12.5,
                 after=dict(faith=10.5, pantheon=a["belief"]), free_births=[unit] if birth else [])
    trial["after"].update(faith=10.5, units=[dict(unit, formation=0)] if birth else [])
    accord.effect(trial, proof, 1)
    for bad in (dict(proof, cost=25.0), dict(proof, free_births=[] if birth else [unit]),
                dict(proof, after=dict(faith=23.0, pantheon=a["belief"]))):
        with pytest.raises(ValueError):
            accord.effect(trial, bad, 1)


@pytest.mark.parametrize("mask", range(8))
def test_optional_suffix_is_exact_and_masked(mask):
    ordinary = [dict(type="end_turn"), dict(type="fortify", unit=11)]
    eligible = [dict(type="choose_dedication", dedication="free_inquiry"), offer(),
                dict(type="choose_pantheon", belief="fertility_rites")]
    menu = ordinary + [a for bit, a in zip((1, 2, 4), eligible) if mask & bit]
    proof = dict(eligible=eligible, base=2, effect=None, error=None)
    accord.check_menu(menu, proof, mask, 2, 1, [])
    for bad in (ordinary + [dict(type="make_peace", player=0)], menu + [offer()],
                ordinary + [dict(offer(), give_gold=5.0)], menu + [dict(type="fortify", unit=2)]):
        with pytest.raises(ValueError):
            accord.check_menu(bad, proof, mask, 2, 1, [])
    with pytest.raises(ValueError):
        accord.check_menu(menu, proof, mask, 1, 1, [])
    with pytest.raises(ValueError):
        accord.check_menu(menu, proof, mask, 2, 1, [offer()])


def encoded(records):
    return "".join(accord.TAG + compact(r, sort=True).decode() + "\n" for r in records)


@pytest.fixture(scope="module")
def grid():
    # An intentionally negative forecast. Replay all old Expanded turns as
    # though none of the newly enabled families had an available offer.
    records = []
    for record in accord.anchors():
        item = dict(seed=record["seed"], seat=record["seat"], branches=[])
        records.append(item)
        for branch in record["branches"]:
            decisions = []
            item["branches"].append(dict(branch=branch["branch"], decisions=decisions))
            for row in (branch["search"] or {}).get("observations", []):
                if not row["trials"]:
                    continue
                trials = []
                for mask, old in product(range(8), row["trials"][2:]):
                    proofs = [dict(eligible=[], base=len(s["menu"]), effect=None, error=None) for s in old["steps"]]
                    trials.append(dict(deepcopy(old), mask=mask, proofs=proofs))
                decisions.append(dict(turn=row["state"]["turn"], trials=trials))
    return records


def test_negative_panel_keeps_every_assignment_and_the_forecast_failure(grid):
    report = accord.verify(encoded(grid))
    assert report["scope"] == "engineering" and report["promotion"] == "HOLD"
    assert len(report["trials"]) == 144 and len(report["pairs"]) == 288
    assert not report["forecast"]["met"]
    assert sum(t["paid_settlers"] for t in report["trials"]) == 32
    assert all(not t["paid_moves"] for t in report["trials"])


@pytest.mark.parametrize("change", [
    lambda r: r.pop(), lambda r: r.reverse(), lambda r: r[0]["branches"].reverse(),
    lambda r: r[-1]["branches"][0]["decisions"].append({}),
    lambda r: r[0]["branches"][1]["decisions"].pop(),
    lambda r: r[0]["branches"][0]["decisions"][0].update(turn=0),
])
def test_incomplete_or_reassigned_grid(grid, change):
    records = deepcopy(grid)
    change(records)
    with pytest.raises(ValueError):
        accord.verify(encoded(records))


@pytest.mark.parametrize("change", [
    lambda t: t.pop(), lambda t: t[0].update(mask=False), lambda t: t[1].update(variant="V0"),
    lambda t: t[2]["steps"][0]["before"].update(gold=999.0),
    lambda t: t[0]["proofs"].pop(), lambda t: t[0]["proofs"][0].update(error="refusal"),
    lambda t: t[7]["proofs"][1].update(effect=peace()), lambda t: t[4]["report"].update(plans=2),
    lambda t: t[5]["report"]["ledger"][0]["action"].update(tech="writing"),
    lambda t: t[0]["steps"][0]["menu"].reverse(),
    lambda t: t[8]["proofs"][2].update(eligible=[offer()]),
])
def test_changed_trial(grid, change):
    records = deepcopy(grid)
    change(records[0]["branches"][0]["decisions"][0]["trials"])
    with pytest.raises(ValueError):
        accord.verify(encoded(records))
