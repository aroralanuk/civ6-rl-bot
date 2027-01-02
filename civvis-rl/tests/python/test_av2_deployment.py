"""Synthetic receipts at the same six eligible and two excluded prefixes."""
from copy import deepcopy
import json

import pytest

from scripts.av2 import boundary, deployment as dep
from scripts.av2.causes import compact
from scripts.av2.screen_receipts import _replay_action

END = {"type": "end_turn"}


def _stamp(prior, seat, order, state, units, gold):
    log = boundary.log_after(prior["log"], [[seat, _replay_action(order)]])
    return dict(game=state * 16, log=log.split(":")[1], length=prior["length"] + 1,
                view=state * 64, turn=dict(prior["turn"], orders=prior["turn"]["orders"] + 1),
                gold=gold, faith=3.0, units=units)


def _branch(row, i):
    w = row["evidence"]["witness"]
    cmp = row["comparisons"][i]
    b = w[cmp["branch"]]
    seat = row["seat"]
    units = [dict(id=w[k]["unit"], owner=seat, kind=kind, formation=0, moves=1.0, pos=w[k]["to"])
             for k, kind in [("leave", "warrior"), ("other", "builder")]]
    turn = dict(seat=seat, turn=w["turn"], orders=w["orders"] + (i == 0), refused=[], produced=[])
    start = dict(game=cmp["before"], log=str(i) * 16, length=44, view="4"*64,
                 turn=turn, gold=w["gold"], faith=3.0, units=units)
    born = dict(id=b["newborn"], owner=seat, kind="warrior", formation=0, moves=2.0, pos=w["center"])
    paid = _stamp(start, seat, w["buy"], "a", units + [born], b["gold_after"])
    last = _stamp(paid, seat, b["deploy"], "b",
                  units + [dict(born, pos=b["arrival"], moves=0.0)], b["gold_after"])
    # The synthetic pre-state has its own action chain.
    b["log"] = last["log"]
    cmp["after"] = last["game"]
    stock = [END] + [dict(type="fortify", unit=x) for x in range(1, b["buy_index"])]
    menu = stock[:b["deploy_index"]] + [b["deploy"]]
    proposal = dict(b["deploy"], unit=1 << 20)
    cells = []
    for setting in range(8):
        buy = setting >= 4
        bound = setting >= 6
        retry = setting % 2 and not bound
        arrived = bound or setting == 5
        attempts = [[len(stock), w["buy"]]] if buy else []
        if arrived:
            attempts.append([b["deploy_index"], b["deploy"]])
        cells.append(deepcopy(dict(bits=f"{setting:03b}", proposed=proposal,
                                   paid=dict(state=paid, menu=menu) if buy else None,
                                   request=(b["deploy"] if bound else proposal) if buy else None,
                                   retry=(b["deploy"] if buy else END) if retry else None,
                                   binding_error=None, retry_error=None, attempts=attempts,
                                   after=last if arrived else paid if buy else start)))
    return dict(before=start, stock=stock, restored=stock + [w["buy"]], inputs=["d"*64, "e"*64],
                target=w["hills"][0], buy=w["buy"], quote=w["quote"], cells=cells)


@pytest.fixture
def cases(monkeypatch):
    earlier = dep.anchors()
    result = []
    for row in earlier:
        e = row["evidence"]
        prefix = e.get("prefix", [[0, END]] * row["prefix_len"])
        branches = []
        for i, name in enumerate(("blocked", "open")):
            if "witness" in e:
                w = e["witness"]
                setup = ([[w["setup_indices"][0], w["other"]], [w["blocked_clear_index"], w["leave"]]]
                         if i == 0 else [[w["setup_indices"][1], w["leave"]]])
                branches.append(dict(branch=name, setup=setup, trial=_branch(row, i)))
            else:
                branches.append(dict(branch=name, setup=[], trial=None))
        result.append(dict(seed=row["seed"], seat=row["seat"], prefix=prefix, branches=branches))
    monkeypatch.setattr(dep, "anchors", lambda: deepcopy(earlier))
    return deepcopy(result), deepcopy(earlier)


def _log(cases):
    trials, anchors = cases
    starts = [f"av2_narrow start {a['seed']} seat={a['seat']} arm={arm}"
              for a in anchors for arm in ("M", "one")]
    lines = [*starts]
    for trial, anchor in zip(trials, anchors, strict=True):
        lines += ["av2_deployment case " + compact(trial).decode(), "av2_narrow case " + json.dumps(anchor)]
    return "\n".join(lines) + "\n"


def test_replays_all_submissions_and_charges_only_triggered_retries(cases):
    text = "test narrow::one_appended_offer_closes_the_scripted_gap ... " + _log(cases)
    report = dep.verify(text)
    assert report["promotion"] == "HOLD"
    assert report["totals"] == dict(assigned=64, eligible=48, purchased=24, arrived=18,
                                   binding_attempted=12, replanned=18, decisions=42)
    assert report["forecast_met"] is True
    assert len(report["witnesses"]) == 6
    assert report["prefixes"][-1]["reason"] == "terrain"
    assert report["cells"]["101"]["arrived"] == 6
    assert report["cells"]["111"]["replanned"] == 0


@pytest.mark.parametrize("mutate", [
    lambda text: text + text, lambda text: text.rsplit("av2_narrow case", 1)[0],
    lambda text: text.replace("arm=M", "arm=one", 1),
    lambda text: text.replace("av2_deployment case", "av2_deployment skip", 1),
    lambda text: text + "av2_deployment start 100123\n",
    lambda text: text.replace('case {', 'case {"seat":0,', 1),
    lambda text: text.replace('av2_narrow start 100123 seat=0 arm=M', ''),
])
def test_closed_stream(cases, mutate):
    with pytest.raises(ValueError):
        dep.verify(mutate(_log(cases)))


@pytest.mark.parametrize("mutate", [
    lambda r: r[0][0].update(seat=False),
    lambda r: r[0][0]["prefix"].pop(), lambda r: r[0][0]["prefix"][0].reverse(),
    lambda r: r[0][1]["branches"].reverse(), lambda r: r[0][3]["branches"].pop(),
    lambda r: r[0][1]["branches"][0]["setup"].reverse(),
    lambda r: r[0][2]["branches"][1]["setup"][0].__setitem__(0, True),
    lambda r: r[0][3]["branches"][1].update(trial=r[0][1]["branches"][1]["trial"]),
    lambda r: r[0][0]["branches"][0].update(trial=None),
    lambda r: r[1][0]["comparisons"][0].update(stock_len=True),
    lambda r: r[1][1]["evidence"]["witness"]["open"].update(log="9"*16),
    lambda r: r[0][1]["branches"][1].update(extra=True),
])
def test_cannot_substitute_prefix_or_hide_exclusion(cases, mutate):
    mutate(cases)
    with pytest.raises(ValueError):
        dep.verify(_log(cases))


@pytest.mark.parametrize("mutate", [
    lambda t: t["inputs"].__setitem__(1, t["inputs"][0]),
    lambda t: t["restored"].reverse(), lambda t: t["stock"].pop(),
    lambda t: t["restored"].append(t["buy"]), lambda t: t.update(target=[17, 4]),
    lambda t: t.update(quote=True), lambda t: t["buy"].update(city=False),
    lambda t: t["before"].update(game="f"*16), lambda t: t["before"]["turn"].update(seat=False),
    lambda t: t["before"]["turn"].update(orders=1), lambda t: t["before"]["units"].pop(),
    lambda t: t["cells"].reverse(), lambda t: t["cells"].pop(),
    lambda t: t["cells"][0]["after"].update(faith=4.0),
    lambda t: t["cells"][0].update(retry=END), lambda t: t["cells"][1].update(retry=None),
    lambda t: t["cells"][1]["attempts"].append([0, END]),
    lambda t: t["cells"][3].update(request=END), lambda t: t["cells"][2].update(bits="011"),
    lambda t: t["cells"][4]["proposed"].update(unit=11),
    lambda t: t["cells"][4]["request"].update(to=[17, 4]),
    lambda t: t["cells"][4]["paid"]["state"].update(gold=1.0),
    lambda t: t["cells"][4]["paid"]["state"]["units"][-1].update(owner=False),
    lambda t: t["cells"][4]["paid"]["state"]["units"][-1].update(formation=True),
    lambda t: t["cells"][4]["paid"]["state"]["units"][-1].update(moves=0.0),
    lambda t: t["cells"][4]["paid"]["state"]["units"].append(t["before"]["units"][0]),
    lambda t: t["cells"][4]["after"].update(length=999),
    lambda t: t["cells"][5]["paid"]["menu"].pop(),
    lambda t: t["cells"][5]["retry"].update(unit=1 << 20),
    lambda t: t["cells"][5]["attempts"][1][1].update(unit=2),
    lambda t: t["cells"][5]["after"]["turn"].update(orders=5),
    lambda t: t["cells"][5]["after"].update(log="7"*16),
    lambda t: t["cells"][5]["after"]["units"][-1].update(pos=[16, 5]),
    lambda t: t["cells"][6].update(retry=END), lambda t: t["cells"][6]["request"].update(unit=2),
    lambda t: t["cells"][6]["attempts"][0].__setitem__(0, True),
    lambda t: t["cells"][6]["after"]["units"][0].update(moves=0),
    lambda t: t["cells"][7]["after"].update(game="e"*16),
    lambda t: t["cells"][7]["attempts"].pop(),
    lambda t: t["cells"][7].update(retry=t["cells"][7]["request"]),
    lambda t: t["cells"][6].update(binding_error="roster_changed"),
    lambda t: t["cells"][5].update(retry_error="deployment choice missing or ambiguous in exposed menu"),
    lambda t: t["cells"][5]["attempts"][1][1].update(to=[15, 6]),
])
def test_rejects_false_receipts(cases, mutate):
    mutate(cases[0][0]["branches"][0]["trial"])
    with pytest.raises(ValueError):
        dep.verify(_log(cases))


def test_failed_binding_does_not_drop_the_purchase_or_its_retry_twin(cases):
    cells = cases[0][0]["branches"][0]["trial"]["cells"]
    for i in [6, 7]:
        cells[i].update(binding_error="roster_changed", request=None)
    cells[6].update(attempts=cells[4]["attempts"], after=cells[4]["after"])
    cells[7].update(retry=cells[5]["retry"])
    report = dep.verify(_log(cases))
    assert not report["forecast_met"]
    assert report["cells"]["110"]["arrived"] == 5
    assert report["cells"]["111"]["replanned"] == 1
    assert report["totals"]["purchased"] == 24
    assert len(report["failures"]) == 2


MOBILITY_ERROR = "expected one mobile Warrior at the center and the quoted debit"
MISSING_OFFER = "deployment choice missing or ambiguous in exposed menu"


def _failed_retry(cells, i, reason):
    cells[i].update(retry=None, attempts=deepcopy(cells[4]["attempts"]), after=deepcopy(cells[4]["after"]),
                    retry_error=reason)


def _no_arrivals(trial):
    cells = trial["cells"]
    _failed_retry(cells, 5, MOBILITY_ERROR)
    for i in (6, 7):
        cells[i].update(request=None, binding_error="roster_changed",
                        attempts=deepcopy(cells[4]["attempts"]), after=deepcopy(cells[4]["after"]))
    cells[7]["retry_error"] = MOBILITY_ERROR


def test_failed_replan_still_costs_one_plan(cases):
    cells = cases[0][0]["branches"][0]["trial"]["cells"]
    _failed_retry(cells, 5, MOBILITY_ERROR)
    report = dep.verify(_log(cases))
    assert not report["forecast_met"]
    assert report["cells"]["101"]["arrived"] == 5
    assert report["cells"]["101"]["replanned"] == 6
    assert len(report["failures"]) == 1


def test_no_arrivals_retain_charges_but_no_movement_credit(cases):
    for row in cases[0]:
        for b in row["branches"]:
            if b["trial"] is not None:
                _no_arrivals(b["trial"])
    report = dep.verify(_log(cases))
    assert not report["forecast_met"] and len(report["failures"]) == 18
    assert report["totals"] == dict(assigned=64, eligible=48, purchased=24, arrived=0,
                                    binding_attempted=12, replanned=24, decisions=24)


def test_buy_must_connect_to_the_reference_even_without_a_trial_move(cases):
    trial = cases[0][0]["branches"][0]["trial"]
    _no_arrivals(trial)
    before = trial["before"]
    before["log"] = "1" * 16
    next_log = boundary.log_after(before["log"], [[before["turn"]["seat"], _replay_action(trial["buy"])]])
    for cell in trial["cells"][:4]:
        cell["after"]["log"] = before["log"]
    for cell in trial["cells"][4:]:
        cell["paid"]["state"]["log"] = cell["after"]["log"] = next_log.split(":")[1]
    with pytest.raises(ValueError, match="reference"):
        dep.verify(_log(cases))


@pytest.mark.parametrize("i", [1, 3, 5, 7])
def test_failed_retry_cannot_deny_an_exposed_move_or_end(cases, i):
    trial = cases[0][0]["branches"][0]["trial"]
    cells = trial["cells"]
    if i < 4:
        cells[i].update(retry=None, retry_error=MISSING_OFFER)
    else:
        if i == 7:
            _no_arrivals(trial)
        _failed_retry(cells, i, MISSING_OFFER)
    with pytest.raises(ValueError, match="retry"):
        dep.verify(_log(cases))


def test_identical_retries_must_agree_after_failed_binding(cases):
    trial = cases[0][0]["branches"][0]["trial"]
    cells = trial["cells"]
    for i in (6, 7):
        cells[i].update(binding_error="roster_changed", request=None)
    cells[6].update(attempts=cells[4]["attempts"], after=cells[4]["after"])
    cells[7].update(retry=cells[5]["retry"])
    _failed_retry(cells, 5, MOBILITY_ERROR)
    with pytest.raises(ValueError, match="retry"):
        dep.verify(_log(cases))
