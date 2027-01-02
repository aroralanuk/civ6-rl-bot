"""Invented EndTurn continuations on the public engineering anchors. No simulator."""
from copy import deepcopy
from itertools import product

import pytest

from scripts.av2 import boundary, choice, choice_effects as effects, choice_turn, deployment as d
from scripts.av2.causes import compact, decode


def planner(start, bank):
    return dict(gold=float(bank), overflow=False, strategy=None,
                view=start["view"] if bank == start["gold"] else f"{bank:064x}",
                requests=[dict(action=d.END, target=None)])


def receipt(trial, phase, variant):
    paid = trial["cells"][4]["paid"]
    start, menu = ((paid["state"], paid["menu"]) if phase == "paid" else
                   (trial["before"], trial["stock" if phase == "stock" else "restored"]))
    seat, turn = start["turn"]["seat"], start["turn"]["turn"]
    before = dict(start, current=seat, turn=turn, cities={"5": [seat, None]},
                  units=[dict(u, linked_to=None) for u in start["units"]])
    after = dict(before, current=1-seat, turn=turn+seat, game="a"*16, view="b"*64,
                 length=before["length"]+1, log=boundary.log_after(before["log"], [[seat, d.END]])[8:])
    selected = dict(plan=1, offset=0, prefix_len=len(menu), index=0, synthetic=False, expansion=False)
    attempt = dict(selection=selected, action=d.END, refused=False)
    entry = dict(plan=1, offset=0, action=d.END, status="applied" if variant == "L" else "exact")
    report = dict.fromkeys(choice_turn._COUNTS, 0)
    report.update(turn=turn, commits=1, plans=1, ai_clones=1, original_requests=1,
                  native_refreshes=int(variant[0] != "V"), attempts=[attempt], ledger=[entry], movements=[])
    run = dict(phase=phase, variant=variant, steps=[dict(attempt, before=before, after=after, menu=menu)],
               automatic=[], report=report)
    if variant == "V0":
        run["observed"] = planner(start, start["gold"])
    return run


@pytest.fixture(scope="module")
def clean():
    rows = []
    for line in choice.PARENT.read_bytes().splitlines():
        if not line.startswith(b"av2_deployment case "):
            continue
        row = decode(line.split(b" ", 2)[2])
        branches = []
        for b in row["branches"]:
            trial = b["trial"]
            runs = [receipt(trial, p, v) for p, v in product(effects.PHASES, effects.VARIANTS)] if trial else []
            banks = [planner(trial["before"], n) for n in choice.BANKS] if trial else []
            branches.append(dict(branch=b["branch"], reason=None if trial else "terrain",
                                 trials=runs, balances=banks))
        rows.append(dict(seed=row["seed"], seat=row["seat"], branches=branches))
    return rows


def encode(rows):
    return "".join("av2_choice case " + compact(row).decode() + "\n" for row in rows)


def test_controlled_end_and_terrain(clean):
    text = encode(clean)
    result = choice.verify(text)
    assert result["promotion"] == "HOLD"
    assert result["cells"]["paid"]["V2"]["moved"] == 0
    assert result["audit"]["indexed"] == 126 and result["audit"]["automatic"] == 0
    assert result["audit"]["paired_equal_orders"] == 42
    assert result["audit"]["forecast_met"]
    assert len(result["treasury"]) == 16 and all(t["frames"] == 6 for t in result["treasury"])
    assert choice.extract("unrelated line\n"+text) == text


@pytest.mark.parametrize("mutate", [
    lambda r: r.pop(),
    lambda r: r.reverse(),
    lambda r: r.append(r[-1]),
    lambda r: r[0].update(seat=False),
    lambda r: r[-1]["branches"][0].update(reason=None),
    lambda r: r[-1]["branches"][1].update(trials=[{}]),
    lambda r: r[-1]["branches"][1].update(balances=[{}]),
    lambda r: r[1]["branches"].reverse(),
])
def test_assignments(clean, mutate):
    rows = deepcopy(clean)
    mutate(rows)
    with pytest.raises(ValueError):
        choice.verify(encode(rows))


@pytest.mark.parametrize("mutate", [
    lambda b: b["trials"].pop(),
    lambda b: b["trials"].reverse(),
    lambda b: b["trials"][7].update(variant="V1"),
    lambda b: b["balances"].pop(),
    lambda b: b["balances"][0].update(overflow=True),
    lambda b: b["balances"][9].update(gold=280.),
    lambda b: b["balances"][10].update(view=b["balances"][9]["view"]),
    lambda b: b["balances"][4]["requests"][0].update(target=False),
    lambda b: b["balances"][3].update(strategy={}),
    lambda b: b["trials"][0]["steps"][0]["menu"].reverse(),
    lambda b: b["trials"][1]["steps"][0]["before"].update(view="a"*64),
    lambda b: b["trials"][2]["steps"][0]["after"].update(log="1"*16),
    lambda b: b["trials"][2]["steps"][0]["after"].update(current=0),
    lambda b: b["trials"][2]["steps"][0]["after"].update(turn=18),
    lambda b: b["trials"][3]["report"].update(commits=0),
    lambda b: b["trials"][4]["observed"]["requests"][0].update(action={"type": "fortify"}),
    lambda b: b["trials"][5].update(automatic=[b["trials"][5]["steps"][0]]),
    lambda b: b["trials"][11]["observed"]["requests"][0].update(target=123),
    lambda b: b["trials"][14]["steps"][0]["before"]["units"][-1].update(kind="builder"),
    lambda b: b["trials"][14]["steps"][0]["before"].update(gold=80.),
    lambda b: b["trials"][17]["steps"][0]["before"].update(cities={}),
    lambda b: b["trials"][18]["observed"].update(gold=80.),
    lambda b: b["trials"][20]["steps"][0]["menu"].pop(),
])
def test_no_detached_measurements(clean, mutate):
    rows = deepcopy(clean)
    mutate(rows[0]["branches"][0])
    with pytest.raises(ValueError):
        choice.verify(encode(rows))


def test_hypothetical_purchase_is_separate(clean):
    rows = deepcopy(clean)
    one = rows[0]["branches"][0]
    buy = one["trials"][7]["steps"][0]["menu"][-1]
    one["balances"][-1]["requests"].insert(0, dict(action=buy, target=None))
    result = choice.verify(encode(rows))
    assert result["treasury"][-1]["warrior"] == 1
    assert result["audit"]["forecast_met"]


@pytest.mark.parametrize("suffix", ["av2_choice case {}\n", "av2_choice extra\n", "av2_choice case {", "!\n"])
def test_strict_excerpt(clean, suffix):
    with pytest.raises(ValueError):
        choice.verify(encode(clean) + suffix)


def _singletons(rows):
    # This is an invented two-order sequence. Only the indexed count differs.
    pair = rows[0]["branches"][0]["trials"]
    action = dict(type="produce", city=5, item={"unit": "scout"})
    for run in (pair[0], pair[7]):
        step = run["steps"][0]
        before = step["before"]
        middle = dict(before, log=boundary.log_after(before["log"], [[0, action]])[8:],
                      length=before["length"]+1, game="7"*16, view="8"*64)
        end = dict(step["after"], length=middle["length"] + 1,
                   log=boundary.log_after(middle["log"], [[0, d.END]])[8:])
        step.update(action=action, after=middle)
        step["selection"]["index"] = step["menu"].index(action)
        close = dict(action=d.END, refused=False, before=middle, after=end)
        automatic = run["phase"] == "stock"
        if automatic:
            run["automatic"].append(close)
        else:
            run["steps"].append(dict(close, menu=[d.END, step["menu"][-1]],
                                     selection=dict(step["selection"], offset=1, index=0, prefix_len=2)))
        ledger = [dict(plan=1, offset=0, action=action, status="applied"),
                  dict(plan=1, offset=1, action=d.END, status="advanced" if automatic else "applied")]
        run["report"].update(ledger=ledger, original_requests=2,
                             attempts=[{k: s[k] for k in ("refused", "action", "selection")} for s in run["steps"]])


def test_automatic_end_and_chosen_end_can_have_equal_order_histories(clean):
    rows = deepcopy(clean)
    _singletons(rows)
    check = choice.verify(encode(rows))
    assert check["audit"]["automatic"] == 1
    assert check["audit"]["paired_equal_orders"] == 42
    assert check["stock_vs_one"]["L"]["changed_actions"] == 1
    assert check["stock_vs_one"]["L"]["delta"]["decisions"] == 1


@pytest.mark.parametrize("where", ("before", "after"))
def test_singleton_end_cannot_detach(clean, where):
    rows = deepcopy(clean)
    _singletons(rows)
    rows[0]["branches"][0]["trials"][0]["automatic"][0][where]["log"] = "9"*16
    with pytest.raises(ValueError):
        choice.verify(encode(rows))


def test_keep_complete_strategy_on_each_projection(clean):
    rows = deepcopy(clean)
    frame = rows[0]["branches"][0]["balances"][6]
    frame["strategy"] = dict(strategy="Expansion", victory_target=None, rush=False, assessed_turn=17,
                             threatened_city=None, target_player=None, target_city=None, desired_cities=4,
                             peace_offers=[], peace_routed=[], peace_asks_city=[], forces=[], war=None)
    assert choice.verify(encode(rows))["treasury"][6]["strategies"] == {"Expansion": 1, "unknown": 5}
    del frame["strategy"]["forces"]
    with pytest.raises(ValueError):
        choice.verify(encode(rows))


@pytest.mark.parametrize("prop", ["gold", "kind", "pos", "owner", "moves", "id"])
def test_warrior_purchase_uses_live_payment_and_body(prop):
    row = choice._controls()[0]
    trial = row["branches"][0]["trial"]
    witness = d.anchors()[0]["evidence"]["witness"]
    before = receipt(trial, "one", "L")["steps"][0]["before"]
    after = receipt(trial, "paid", "L")["steps"][0]["before"]
    step = dict(before=before, after=after, action=witness["buy"], refused=False)
    args = step, before, witness, 0, before["turn"], witness["blocked"]["newborn"], False
    assert choice._transition(*args) == after
    if prop == "gold":
        after[prop] += 1
    else:
        body = after["units"][-1]
        body[prop] = dict(kind="scout", pos=[16, 6], owner=1, moves=0., id=12)[prop]
    with pytest.raises(ValueError):
        choice._transition(*args)


def _settler():
    action = dict(type="buy", city=5, unit="settler", formation=0, currency="gold")
    actor = dict(id=19, owner=1, kind="settler", pos=[5, 6], formation=0, moves=2, linked_to=None)
    before = dict(gold=445., faith=17., units=[])
    step = dict(action=action, refused=False, before=before, after=dict(before, gold=285., units=[actor]))
    proof = dict(city=5, price=160., currency="gold", debit=160., population=[4, 3], birth=19, plot=None)
    return step, proof


@pytest.mark.parametrize("change", ["debit", "price", "cash", "other", "seat", "unit", "birth", "extra", "absent"])
def test_earned_settler_requires_matching_payment_and_birth(change):
    from scripts.av2 import earned
    step, proof = _settler()
    assert earned.payment(step, proof, 1) == 19
    after = step["after"]
    if change in ("debit", "price", "birth"):
        proof[change] += 1
    elif change == "absent":
        proof = None
    elif change == "cash":
        after["gold"] += 1.
    elif change == "other":
        after["faith"] += 1.
    elif change == "extra":
        after["units"].append(dict(after["units"][0], id=21))
    else:
        after["units"][0].update({"owner": 0} if change == "seat" else {"kind": "scout"})
    with pytest.raises(ValueError):
        earned.payment(step, proof, 1)


@pytest.mark.parametrize("field", ["owner_city", "owned_tiles"])
def test_earned_plot_requires_both_ownership_records(field):
    from scripts.av2 import earned
    step, proof = _settler()
    step.update(action=dict(type="buy_plot", city=5, pos=[2, 6], cost=35.),
                after=dict(step["before"], gold=410.))
    proof.update(price=35., debit=35., birth=None, population=[4,4],
                 plot=dict(owner_city=[None,5], owned_tiles=[False,True]))
    assert earned.payment(step, proof, 1) is None
    proof["plot"][field][1] = proof["plot"][field][0]
    with pytest.raises(ValueError):
        earned.payment(step, proof, 1)


def test_first_earned_request_does_not_depend_on_execution():
    from scripts.av2 import earned
    unit = _settler()[0]["action"]
    plot = dict(type="buy_plot", city=5, pos=[2,6], cost=35.)
    assert earned.first_requests([[d.END], [plot], [plot], [unit]]) == [1, 3]
    assert earned.first_requests([[unit, plot]]) == [0]
    assert earned.first_requests([[d.END]]) == []
    assert earned.first_requests([[plot], [d.END]]) == [0]


def _wrap():
    a = dict(projected=-1, actual=0)
    def part(n):
        import hashlib
        val = {"0": n}
        blob = compact(val)
        return dict(present=True, value=val, bytes=len(blob), sha256=hashlib.sha256(blob).hexdigest())
    return dict(view="c"*64, projected_sha256="d"*64, actual_sha256="e"*64,
                fields=["agenda_view"], agenda_view=a,
                differences={"agenda_view": {k: part(n) for k,n in a.items()}})


@pytest.mark.parametrize("change", ["absent", "digest", "keys", "view", "amount", "equal"])
def test_closing_mismatch_requires_matching_public_panels(change):
    from scripts.av2 import earned
    x = _wrap()
    earned.check_panel(x, "c"*64, 0)
    if change == "absent":
        x["agenda_view"]["actual"] = None
    elif change == "digest":
        x["differences"]["agenda_view"]["actual"]["sha256"] = "0"*64
    elif change == "keys":
        x["fields"] = []
    elif change == "view":
        x["view"] = "b"*64
    elif change == "equal":
        x["projected_sha256"] = x["actual_sha256"]
    else:
        x["differences"]["agenda_view"]["actual"]["bytes"] += 1
    with pytest.raises(ValueError):
        earned.check_panel(x, "c"*64, 0)


def _waiting():
    before = dict(turn=17, current=0, gold=80., game="0"*16, log="3"*16, length=34, view="4"*64,
                  faith=0., units=[], cities={"5":[0, None]})
    log = [[0, d.END], [1, d.END]]
    after = dict(before, turn=18, gold=85., game="5"*16, view="6"*64,
                 log=boundary.log_after(before["log"], log)[8:], length=36)
    return before, dict(state=after, history=compact(log).decode(),
                        frame=planner(after, 85), trials=[])


@pytest.mark.parametrize("change", ["end", "prior", "log", "length", "seat", "view", "cash", "menu", "missing"])
def test_passive_frame_is_a_continuation_of_the_same_opening(change):
    from scripts.av2 import earned
    before, row = _waiting()
    assert earned.advance(before, row, 0) == [d.END]
    if change == "end":
        wrong = [[0, {"type": "fortify", "unit": 12}], [1, d.END]]
        row["history"] = compact(wrong).decode()
        row["state"]["log"] = boundary.log_after(before["log"], wrong)[8:]
    elif change == "prior":
        before["turn"] += 1
    elif change == "length":
        row["state"]["length"] += 1
    elif change == "seat":
        row["state"]["current"] = 1
    elif change == "log":
        row["state"]["log"] = "0"*16
    elif change == "menu":
        row["frame"]["requests"][0]["target"] = False
    elif change == "missing":
        row["frame"] = None
    else:
        row["frame"]["view" if change == "view" else "gold"] = "7"*64 if change == "view" else 86.
    with pytest.raises(ValueError):
        earned.advance(before, row, 0)


def _searched():
    before, row = _waiting()
    return dict(origin=before, observations=[row], stop="no_end",
                exception={"stock": [{"type":"keep_city","city":5}], "expanded": [{"type":"keep_city","city":5}]})


@pytest.mark.parametrize("change", ["empty", "no_trial", "more", "fake_stop", "missing_stop", "unmatched"])
def test_negative_search_preserves_earliest_request_and_stop(change):
    from scripts.av2 import earned
    x = _searched()
    assert earned.search(x, x["origin"], 0)["choices"] == []
    anchor = deepcopy(x["origin"])
    row = x["observations"][0]
    if change == "empty":
        x["stop"] = "limit"
        x["exception"] = None
    elif change == "no_trial":
        row["frame"]["requests"][0]["action"] = _settler()[0]["action"]
    elif change == "more":
        row["trials"].append({})
    elif change == "fake_stop":
        x["exception"] = dict(stock=[d.END], expanded=[d.END])
    elif change == "missing_stop":
        del x["exception"]
    else:
        x["origin"]["game"] = "7"*16
    with pytest.raises(ValueError):
        earned.search(x, anchor, 0)


@pytest.mark.parametrize("change", ["order", "phase", "menu", "clock", "payment", "effect", "action"])
def test_matched_teacher_turn_requires_clocks_and_shared_menu_prefix(clean, change):
    from scripts.av2 import earned
    runs = []
    for t in clean[0]["branches"][0]["trials"]:
        if t["phase"] == "paid" or t["variant"] not in ("V0", "V1"):
            continue
        r = deepcopy(t)
        r.pop("observed", None)
        r.update(phase="stock" if r["phase"] == "stock" else "expanded", payments=[None])
        runs.append(r)
    state = runs[0]["steps"][0]["before"]
    row = dict(trials=runs, state=state, frame=planner(state, state["gold"]))
    assert all(p["common"] == 1 and p["additional_offers"] == [1]
               for p in earned._trials(row, [d.END], 0)["pairs"])
    last = runs[-1]["steps"][0]
    if change == "order":
        runs.reverse()
    elif change == "phase":
        runs[-1]["phase"] = "stock"
    elif change == "menu":
        for run in runs[2:]:
            run["steps"][0]["menu"][-1] = {"type":"research", "tech":"writing"}
    elif change == "clock":
        for run in runs:
            run["steps"][0]["after"].update(current=0)
    elif change == "payment":
        runs[-1]["payments"] = []
    elif change == "effect":
        last["after"]["game"] = "f"*16
    else:
        last["before"]["view"] = "f"*64
    with pytest.raises(ValueError):
        earned._trials(row, [d.END], 0)


def _replace_history(before, row, orders):
    row["history"] = compact(orders).decode()
    row["state"].update(length=before["length"] + len(orders),
                        log=boundary.log_after(before["log"], orders)[8:])


@pytest.mark.parametrize("change", ["collapsed", "two_ends", "order", "jump", "unclosed", "extra_opponent"])
def test_passive_search_cannot_hide_a_pending_observation(change):
    from scripts.av2 import earned
    before, row = _waiting()
    orders = [[0, d.END], [1, d.END]]
    auto = [0, {"type": "slot_policy", "policy": "discipline"}]
    _replace_history(before, row, orders + [auto])
    assert earned.advance(before, row, 0) == [d.END]
    if change in ("collapsed", "jump"):
        row["state"]["turn"] += 1
    if change in ("collapsed", "two_ends"):
        orders *= 2
    elif change == "order":
        orders.append([0, {"type": "produce", "city": 5, "item": {"unit": "scout"}}])
    elif change == "unclosed":
        orders.pop()
    elif change == "extra_opponent":
        orders += [[1, d.END]]
    _replace_history(before, row, orders)
    with pytest.raises(ValueError):
        earned.advance(before, row, 0)


def test_matching_physical_end_keeps_the_automatic_source(clean):
    from scripts.av2 import earned
    run = deepcopy(clean[0]["branches"][0]["trials"][0])
    step = run["steps"][0]
    auto = {k: step[k] for k in ("before", "after", "action", "refused")}
    pair = earned._pair(dict(steps=[], automatic=[auto]), run)
    assert pair["split"] is None and pair["common"] == 1
    assert pair["selection_changes"] == [{"order": 0, "stock": None, "expanded": 0}]


def test_an_unused_conditional_is_not_a_broken_prefix():
    from scripts.av2 import earned
    ignored = [{"status": x} for x in ("condition_false", "exact", "cancelled", "synthetic")]
    assert earned.first_break(ignored) is None
    for status in ("unoffered", "arrival", "advanced", "refused"):
        issue = {"status": status}
        assert earned.first_break(ignored[:2] + [issue] + ignored[2:]) == issue
