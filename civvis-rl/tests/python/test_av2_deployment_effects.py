"""Synthetic, already verified Task 29 deployment observations. No game starts."""
from itertools import product
import json

import pytest

from scripts.av2.deployment_effects import summarize


PREFIXES = list(product((100123, 100139), (0, 1), ("blocked", "open")))
BITS = ("000", "001", "010", "011", "100", "101", "110", "111")
TERRAIN = dict(eligible=False, reason="terrain", purchased=None, arrived=None,
               binding_attempted=None, replanned=None, decisions=None)


def receipts():
    # Restored buy available, settings with arrival, settings charged a plan.
    cases = [
        (True, {"101", "110", "111"}, {"001", "011", "101"}),  # either fix works
        (True, {"100", "101"}, {"001", "011", "111"}),  # binding loses an arrival
        None, None, None, None,
        (False, set(), {"001", "011", "101", "111"}),  # no birth
        (True, set(), {"001", "011", "101", "111"}),  # no deployment
    ]
    rows = []
    for i, (seed, seat, branch) in enumerate(PREFIXES):
        for bits in BITS:
            row = dict(seed=seed, seat=seat, branch=branch, bits=bits, origin=f"{i+1:064x}")
            if cases[i] is None:
                row.update(TERRAIN)
            else:
                available, arrivals, retries = cases[i]
                buy = available and bits in {"100", "101", "110", "111"}
                row.update(eligible=True, reason=None, purchased=buy, arrived=bits in arrivals,
                           binding_attempted=available and bits in {"110", "111"},
                           replanned=bits in retries, decisions=int(buy) + int(bits in arrivals))
            rows.append(row)
    return rows


def test_counts_keep_assignments_and_charge_only_submitted_actions():
    report = summarize(receipts())
    assert json.loads(json.dumps(report, allow_nan=False)) == report
    assert report.keys() == {"scope", "promotion", "factors", "prefixes", "cells", "effects"}
    assert (report["scope"], report["promotion"]) == ("engineering", "HOLD")
    assert report["factors"] == ["offer", "binding", "replan"]
    assert [(p["seed"], p["seat"], p["branch"]) for p in report["prefixes"]] == PREFIXES
    counts = [(0, 0, 0, 0, 0), (0, 0, 0, 4, 0), (0, 0, 0, 0, 0), (0, 0, 0, 4, 0),
              (3, 1, 0, 0, 4), (3, 2, 0, 3, 5), (3, 1, 3, 0, 4), (3, 1, 3, 3, 4)]
    assert report["cells"] == {
        bits: dict(assigned=8, eligible=4, purchased=p, arrived=a,
                   binding_attempted=e, replanned=r, decisions=d)
        for bits, (p, a, e, r, d) in zip(BITS, counts, strict=True)
    }


def test_local_opportunity_precedes_retry_and_differs_from_trigger():
    prefixes = summarize(receipts())["prefixes"]
    obs = prefixes[0]["observations"]
    assert tuple(obs) == BITS
    assert obs["011"] == dict(purchased=False, arrived=False, decisions=0, binding_available=False,
                              binding_attempted=False, replan_available=True, replanned=True)
    assert obs["101"] == dict(purchased=True, arrived=True, decisions=2, binding_available=True,
                              binding_attempted=False, replan_available=True, replanned=True)
    assert obs["111"] == dict(purchased=True, arrived=True, decisions=2, binding_available=True,
                              binding_attempted=True, replan_available=False, replanned=False)
    assert obs["100"]["replan_available"] and not obs["100"]["replanned"]
    assert prefixes[6]["observations"]["111"] == obs["011"]
    assert prefixes[7]["observations"]["111"]["replanned"]
    for i in range(2, 6):
        assert prefixes[i]["origin"] == f"{i+1:064x}"
        assert not prefixes[i]["eligible"] and prefixes[i]["reason"] == "terrain"
        assert prefixes[i]["observations"] == {bits: dict.fromkeys(obs[bits]) for bits in BITS}


def test_all_off_contrasts_keep_signed_interactions_and_unreachable_positions():
    def vector(a=0, b=0, c=0, d=0):
        return [a, b, None, None, None, None, c, d]

    effects = summarize(receipts())["effects"]
    expected = {mask: dict(purchased=vector(), arrived=vector(), replan_cost=vector())
                for mask in BITS[1:]}
    expected["100"].update(purchased=vector(1, 1, 0, 1), arrived=vector(0, 1))
    expected["001"].update(replan_cost=vector(1, 1, 1, 1))
    expected["110"].update(arrived=vector(1, -1))
    expected["101"].update(arrived=vector(1), replan_cost=vector(0, -1))
    expected["111"].update(arrived=vector(-1), replan_cost=vector(-1, 1))
    assert effects == expected


def test_all_terrain_retains_every_marker_without_inventing_observations():
    report = summarize([dict(row, **TERRAIN) for row in receipts()])
    assert all(c["assigned"] == 8 and c["eligible"] == 0 for c in report["cells"].values())
    assert all(v == [None] * 8 for e in report["effects"].values() for v in e.values())


def test_zero_arrivals_across_an_entire_eligible_panel_are_measured_zeros():
    rows = receipts()
    for row in rows:
        bought = row["bits"][0] == "1"
        row.update(eligible=True, reason=None, purchased=bought, arrived=False, decisions=int(bought),
                   binding_attempted=bought and row["bits"][1] == "1", replanned=row["bits"][2] == "1")
    report = summarize(iter(rows))
    assert report["cells"]["111"] == dict(assigned=8, eligible=8, purchased=8, arrived=0,
                                          binding_attempted=8, replanned=8, decisions=8)
    assert all(e["arrived"] == [0] * 8 for e in report["effects"].values())


@pytest.mark.parametrize("origin", [None, "F" * 64, "a" * 63, "g" * 64, "b" * 64 + "\n"])
def test_invalid_origin_even_when_constant_within_prefix(origin):
    rows = receipts()
    for row in rows[:8]:
        row["origin"] = origin
    with pytest.raises(ValueError):
        summarize(rows)


@pytest.mark.parametrize("fault", ["absent", "trailing", "missing", "extra", "duplicate", "reordered",
                                   "missing_terrain", "partial_terrain", "one_branch", "not_dict"])
def test_reject_incomplete_or_reordered_assignments(fault):
    rows = receipts()
    if fault == "absent":
        rows.pop()
    if fault == "trailing":
        rows.append(None)
    if fault == "missing":
        del rows[0]["reason"]
    if fault == "extra":
        rows[0]["raw"] = None
    if fault == "duplicate":
        rows[1] = rows[0]
    if fault == "reordered":
        rows[16], rows[17] = rows[17], rows[16]
    if fault == "missing_terrain":
        del rows[16:32]
    if fault == "partial_terrain":
        rows[0].update(TERRAIN)
    if fault == "one_branch":
        for row in rows[:8]:
            row.update(TERRAIN)
    if fault == "not_dict":
        rows[0] = []
    with pytest.raises(ValueError):
        summarize(rows)


@pytest.mark.parametrize("i,patch", [
    (0, dict(seed=100123.0)), (0, dict(seat=False)), (0, dict(bits=0)), (0, dict(branch="open")),
    (7, dict(origin="a" * 64)), (20, dict(origin="f" * 64)),
    (0, dict(eligible=1)), (0, dict(purchased=0)), (0, dict(arrived=0)),
    (0, dict(binding_attempted=0)), (0, dict(replanned=0)), (0, dict(decisions=False)),
    (4, dict(decisions=1.0)), (5, dict(arrived=None)), (0, dict(reason="terrain")),
    (16, dict(eligible=0)), (16, dict(reason=None)), (16, dict(reason="no arrival")),
    (16, dict(purchased=False)), (16, dict(arrived=False)), (16, dict(binding_attempted=False)),
    (16, dict(replanned=False)), (16, dict(decisions=0)),
])
def test_strict_marker_and_observation_types(i, patch):
    rows = receipts()
    rows[i].update(patch)
    with pytest.raises(ValueError):
        summarize(rows)


@pytest.mark.parametrize("i,patch", [
    (0, dict(purchased=True, decisions=1)), (0, dict(arrived=True, decisions=1)),
    (1, dict(decisions=1)), (4, dict(decisions=2)), (5, dict(decisions=1)),
    (4, dict(purchased=False, decisions=0)),
    (6, dict(purchased=False, arrived=False, decisions=0, binding_attempted=False)),
    (2, dict(binding_attempted=True)), (4, dict(binding_attempted=True)),
    (6, dict(binding_attempted=False)), (0, dict(replanned=True)), (1, dict(replanned=False)),
    (5, dict(replanned=False)), (7, dict(replanned=True)), (7, dict(arrived=False, decisions=1)),
])
def test_reject_impossible_switches_and_costs(i, patch):
    rows = receipts()
    rows[i].update(patch)
    with pytest.raises(ValueError):
        summarize(rows)
