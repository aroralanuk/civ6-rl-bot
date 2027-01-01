"""Illustrative production panels including a null effect and competing explanations."""
from copy import deepcopy
import pytest

from scripts.av2 import founding


def yields(n):
    return dict(food=0., production=float(n), culture=0., science=0., gold=0., faith=0.)


def panel(n=5, public=False):
    m = 5 if public else n
    return dict(city=5, pos=[5, 6], total=yields(n), model=yields(m),
                adjustment=yields(n-m) if public else None,
                ledger=dict(center=yields(2), tiles=[[[6, 6], yields(m-2)]],
                            tile_adjustments=[], specialists=[], districts=[]))


def comparison(n):
    return dict(native=panel(n), public=panel(n, True))


def evidence():
    return dict(projected=dict(panel(), city=1048576), baseline=comparison(6), cleared=comparison(5),
                candidates=[dict(resource="iron", pos=[6, 6], tile=yields(4), bare_tile=yields(3),
                                 alone=comparison(6), without=comparison(5))])


def test_source_held_out_and_restored():
    row = founding._score(evidence())
    assert (row["native"], row["observed"], row["projected"], row["correction"]) == (6, 6, 5, 1)
    assert row["isolated"] == [[6, 6]] and row["forecast"]


def test_different_source_is_a_reportable_forecast_miss():
    case = evidence()
    case.update(candidates=[], cleared=comparison(6))
    row = founding._score(case)
    assert not row["forecast"] and row["isolated"] == []


def test_ambiguous_joint_source_is_a_reportable_miss():
    case = evidence()
    second = dict(deepcopy(case["candidates"][0]), pos=[4, 6])
    case["candidates"].insert(0, second)
    for candidate in case["candidates"]:
        candidate["alone"] = comparison(5)
    assert not founding._score(case)["forecast"]


@pytest.mark.parametrize("change", ["adjustment", "identity", "total", "alone", "without", "nan", "duplicate"])
def test_contradictory_observation(change):
    case = evidence()
    if change == "adjustment":
        case["baseline"]["public"]["adjustment"]["production"] = 0
    elif change == "identity":
        case["cleared"]["native"]["city"] = 6
    elif change == "total":
        case["baseline"]["public"]["total"] = yields(5)
    elif change in ("alone", "without"):
        case["candidates"][0][change] = comparison(7)
    elif change == "nan":
        case["baseline"]["public"]["ledger"]["center"] = yields(float("nan"))
    else:
        case["candidates"].append(deepcopy(case["candidates"][0]))
    with pytest.raises(ValueError):
        founding._score(case)


def test_exact_markers():
    text = (founding.TAG + "{}\n") * 4
    assert founding.extract("other\n" + text) == text
    for bad in (text.split("\n", 1)[1], text + text, text + "av2_founding stray\n"):
        with pytest.raises(ValueError):
            founding.extract(bad)
