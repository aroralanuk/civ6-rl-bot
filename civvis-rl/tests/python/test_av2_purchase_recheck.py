"""Invented decisions. Do not open real receipts in the fast suite."""
from copy import deepcopy
from itertools import product

import pytest

from scripts.av2 import choice_turn, accord
from test_av2_choice_turn import END, RESEARCH, entry, board, receipt, step, unit

SCOUT = dict(type="produce", city=5, item=dict(unit="scout"))
PEACE = dict(type="propose_deal", player=1, **accord._terms())
PLOT = dict(type="buy_plot", city=5, pos=[18, 4], cost=25.)
BUILDER = dict(type="buy", city=5, unit="builder", currency="gold", formation=0)


def turn(t=57, arm="full", order=None, refused=False, extra=False):
    buy = order or (PLOT if t == 57 else BUILDER)
    a = board(turn=t, cities={"5": [0, None]})
    b = dict(a, units=[unit(owner=0, kind="builder")]) if t == 58 and not refused else a
    actions = [RESEARCH, dict(type="civic", civic="code_of_laws"),
               dict(type="choose_dedication", dedication="free_inquiry"), PEACE, SCOUT, buy, RESEARCH]
    n = {"stop": 4, "scout": 5, "full": 6}[arm] + extra
    orders = [entry(1, i, order, "cancelled" if i >= n else
                    "refused" if i == 3 or i == 5 and refused else "exact")
              for i, order in enumerate(actions)]
    steps = [step(1, i, o, a if i < 6 else b, a if i < 5 else b,
                  refused=orders[i]["status"] == "refused") for i, o in enumerate(actions[:n])]
    last = steps[-1]["after"]
    steps.append(step(1, 7, END, last, last, synthetic=True))
    return receipt(orders + [entry(1, 7, END, "synthetic")], steps, turn=t, original_requests=7,
                   cancelled=7-n, commits=0, rollbacks=1, synthetic=1,
                   bindings=int(t == 58 and n == 6 and not refused))


def check(args, *, seat=0, variant="V0", cut=(1, 3)):
    choice_turn.validate(*args, seat=seat, turn=args[0]["turn"], variant=variant, after_peace=cut)


@pytest.mark.parametrize("t,arm", product([57, 58], ["scout", "full"]))
def test_recheck_is_opt_in(t, arm):
    trial = turn(t, arm)
    with pytest.raises(ValueError):
        check(trial, cut=None)
    check(trial)
    check(turn(t, "stop"), cut=None)


@pytest.mark.parametrize("t", [57, 58])
def test_refused_purchase_records_a_second_failure(t):
    check(turn(t, refused=True))


@pytest.mark.parametrize("args", [
    dict(cut=(1, 2)), dict(cut=(2, 3)), dict(cut=(1, 4)), dict(variant="R0"),
    dict(variant="V2"), dict(seat=1), dict(cut=(True, 3))])
def test_other_settings_do_not_inherit_the_exception(args):
    with pytest.raises(ValueError):
        check(turn(), **args)


@pytest.mark.parametrize("t,order", [
    (57, BUILDER), (58, PLOT), (57, dict(PLOT, pos=[17, 4])), (57, dict(PLOT, cost=30.)),
    (58, dict(BUILDER, city=8)), (58, dict(BUILDER, unit="warrior")),
    (58, dict(BUILDER, currency="faith")), (55, BUILDER)])
def test_cannot_substitute_another_offer(t, order):
    with pytest.raises(ValueError):
        check(turn(t, order=order))


def test_a_third_order_and_an_interrupted_queue_are_not_released():
    with pytest.raises(ValueError):
        check(turn(extra=True))
    trial = turn()
    trial[0]["ledger"][4]["status"] = "sighting"
    with pytest.raises(ValueError):
        check(trial)


def test_exact_markers():
    from scripts.av2 import purchase_recheck as p
    text = (p.TAG + "{}\n") * 4
    assert p.extract("unrelated\n" + text) == text
    for bad in (text.split("\n", 1)[1], text + text, text + "av2_purchase stray\n"):
        with pytest.raises(ValueError):
            p.extract(bad)
