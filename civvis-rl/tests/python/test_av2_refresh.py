"""Synthetic engineering openings. Neither archive access nor a simulator is needed."""
from copy import deepcopy
from itertools import product, zip_longest
import json

import pytest

from scripts.av2 import boundary, causes, interventions as iv, menu_trials, refresh

END = dict(type="end_turn")
MOVE = dict(type="move", unit=2, to=[4, 5])
SPLITS = [(100123, 0, 0, 2, 6), (100123, 1, 0, 3, 8), (100123, 1, 1, 1, 5),
          (100139, 0, 0, 2, 6), (100139, 1, 0, 1, 4)]


def _history(row, anchor, pick=None):
    seat, turn, d, city, last = (anchor[k] for k in ("seat", "turn", "decision", "city", "budget"))
    last += 1
    menu = [END] + [dict(type="produce", city=city, item=dict(unit=u))
                    for u in ("builder", "scout", "slinger", "warrior")]
    events, reports, choices, refused = [], [], [], []
    initial = dict(game="fnv1a64:" + "0"*16, log="fnv1a64:" + "0"*16, visible="1"*64)
    delayed = True

    def step(action=None, *, offer=None, queues=(), fail=False, fallback=False, status="exact"):
        i = len(choices)
        before = events[-1]["after"] if events else initial
        log = boundary.log_after(before["log"], [[seat, action]] if action else [[1-seat, END]])
        after = dict(before, log=log) if not fail else before
        if offer and i == d-1:
            after = anchor["before"]
        event = dict(turn=t, seat=seat if action else 1-seat, decision=i, before=before, after=after,
                     action=action, source="automatic" if action else "ai_log", queues=list(queues),
                     order_offset=len(attempts) if action else 0, refused=fail if action else None,
                     error="blocked" if fail else None,
                     status=("refused" if fail else "applied") if action else "ai_batch")
        if offer:
            offset = len(ledger) if fallback else sum(entry["plan"] == plan for entry in ledger)
            ledger.append(dict(plan=plan, offset=offset, action=action,
                               status="synthetic" if fallback else "refused" if fail else status))
            event.update(index=offer.index(action), menu=offer, plan=plan, parent=offset,
                         source="fallback" if fallback else "learner_attempt")
            selection = dict(plan=plan, offset=offset, prefix_len=len(offer), index=event["index"],
                             synthetic=fallback, expansion=False)
            attempts.append(dict(selection=selection, action=action, refused=fail))
            choices.append(event)
            if fail:
                refused.append([t, action])
        events.append(event)

    def enqueue(action):
        return [dict(field=str(city), before=[], after=[action["item"]])]

    for t in range(1, 4):
        plan = last if t == turn else 1
        ledger, attempts = [], []
        if seat:
            step()
        if t == turn:
            while len(choices) < d - 2:
                step(MOVE, offer=[END, MOVE])
            found = dict(type="found_city", unit=1)
            step(found, offer=[END, found], queues=[dict(field=str(city), before=None, after=[])])
            step(MOVE, offer=[*menu, MOVE])
            proposal = [dict(action=e["action"], target=None) for e in ledger] + [dict(action=END, target=None)]
            guard = dict(turn=t, decision=d, plan=plan, offset=len(ledger), menu=menu, view="a"*64,
                         proposal=proposal, overflow=False, ledger_prefix=ledger.copy(), city=city,
                         owner=seat, queue=[])
            refreshed = None
            action = menu[pick] if type(pick) is int else menu[2] if pick == "refused" else END
            if pick is not None:
                ledger.append(dict(action=END, offset=len(ledger), plan=plan, status="production_opened"))
                plan += 1
                refreshed = dict(turn=t, decision=d, plan=plan, view=guard["view"], menu=menu, overflow=False,
                                 proposal=[] if pick == "fallback" else [dict(action=action, target=None)])
            fail = pick == "refused"
            delayed = action == END or fail
            step(action, offer=menu, queues=[] if delayed else enqueue(action), fail=fail,
                 fallback=pick == "fallback", status=anchor["v_status"] if pick is None else "exact")
            before = dict(turn=t, current=seat, owner=seat, queue=[])
            after = dict(before, current=1-seat, turn=t+seat) if action == END else (
                before if fail else dict(before, queue=[action["item"]]))
            effect = dict(city=city, owned=[city], before=before, after=after, log=[] if fail else [[seat, action]])
            if action != END:
                step(END)
        elif t == turn + 1:
            if delayed:
                step(menu[2], offer=menu, queues=enqueue(menu[2]))
            step(END)
        else:
            step(END, offer=[END, MOVE])
        if not seat:
            step()
        if attempts:
            reports.append(dict(turn=t, plans=plan, ai_clones=plan, commits=0, rollbacks=plan,
                                ledger=ledger, attempts=attempts))
    terminal = dict(decision=len(choices), after=events[-1]["after"], turn=4, cause="turn_cap")
    run = dict(key=row["key"], variant=row["variant"], arm="original" if pick is None else "refresh",
               settings=dict(mode="V", extra=last-1, fresh_per_turn=False), initial=initial, guard=guard,
               refreshed=refreshed, effect=effect, final=terminal["after"], end_cause=terminal["cause"],
               coverage=dict(decisions=len(choices), turns=len(reports), refusals=refused),
               ttm=dict(winner=None, turn=4, verdict=2, score=[1, 2], power=[1., 1.], cities=[1, 1]))
    return dict(events=events, reports=reports, terminal=terminal, run=run), choices


def _archive(case, history):
    run, end = history["run"], history["terminal"]
    case["row"].update(ttm=run["ttm"], coverage=run["coverage"], ttm_detail=dict(end_cause=end["cause"]))
    events = [dict(arm="N")]
    for e in history["events"]:
        event = dict(e, arm="V", index=e.get("index"), resources=[])
        if "menu" in e:
            offer = event.pop("menu")
            event.update(prefix_len=len(offer), resources=[dict(field="offered_prefix", before=offer, after=None)])
        events.append(event)
    events.append(dict(arm="V", status="terminal", end_cause=end["cause"], **end))
    for report in history["reports"]:
        events.append(dict(arm="V", status="teacher_turn", turn=report["turn"],
                           resources=[dict(field="executor", before=None, after=dict(report, wall_ns=10))]))
    case["events"] = events


@pytest.fixture
def trial():
    cases = {(name, seed, seat): dict(row=dict(variant=name, executor=name[2],
             key=dict(menu_trials.engineering_key(seat), seed=seed)), events=[])
             for name, seed, seat in product(sorted(iv.VARIANTS), iv.SEEDS, range(2))}
    report = causes.read(causes.ROOT / "results/action_v2/screen-receipts-394fdab/report.json")
    records = []
    for (seed, seat, budget, turn, decision), pick in zip(SPLITS, [2, "fallback", 1, "refused", 0], strict=True):
        case = cases[f"M-V-{budget}-checkpoint", seed, seat]
        anchor, = [a for a in report["planners"]["splits"]
                   if (a["seed"], a["seat"], a["budget"]) == (seed, seat, budget)]
        old, left = _history(case["row"], anchor)
        new, right = _history(case["row"], anchor, pick)
        _archive(case, old)
        if pick == 1:
            new["run"]["ttm"]["score"][0] += 1
        changed = [i for i, (a, b) in enumerate(zip_longest(left, right)) if not a or not b or
                   any(a[k] != b[k] for k in ("turn", "index", "action", "refused"))]
        records.append(dict(seed=seed, seat=seat, turn=turn, budget=budget, decision=decision,
                            original=old, refresh=new, changed_decisions=changed, same_summary=pick != 1,
                            same_final=old["run"]["final"] == new["run"]["final"]))
    return json.loads(json.dumps(records)), deepcopy(list(cases.values()))


def _stderr(records):
    lines = []
    for (seed, seat, budget, turn, decision), record in zip(SPLITS, records, strict=True):
        details = f"seat={seat} budget={budget} turn={turn} decision={decision}"
        for arm in ("original", "refresh"):
            lines.append(f"av2_refresh start {seed} {arm} {details}")
        lines.append("av2_refresh record " + json.dumps(record, sort_keys=True))
    return "\n".join(lines) + "\n"


def test_fixed_prefix_trials_include_non_scout_unchanged_and_refused(trial):
    records, cases = trial
    report = refresh.verify(_stderr(records), cases)
    assert json.loads(json.dumps(report)) == report
    assert report["scope"] == "engineering" and report["promotion"] == "HOLD"
    assert report["starts"] == 10 and len(report["cases"]) == 5
    assert report["counts"]["original"] == dict(now=0, deferred=4, absent=1)
    assert report["counts"]["refresh"] == dict(now=2, deferred=2, absent=1)
    assert report["counts"]["changed_at_guard"] == 3
    # A refused production attempt consumes a decision and leaves the game and log intact.
    assert report["counts"]["same_final"] == 3 and report["counts"]["same_summary"] == 4
    assert report["cases"][0]["changed_decisions"] == [6, 7]  # 7 exists only in the original
    scout, fallback, builder, refused, end = [case["refresh"] for case in report["cases"]]
    assert scout["queued"] == dict(unit="scout") and builder["queued"] == dict(unit="builder")
    assert builder["proposal"][0]["action"] == builder["action"]
    assert fallback["source"] == "fallback" and fallback["queue"] == "absent"
    assert fallback["disposition"] == "synthetic" and fallback["proposal"] == []
    assert refused["refused"] and refused["queue"] == "deferred" and refused["queue_turn"] == 3
    assert end["action"] == END and report["cases"][-1]["changed_decisions"] == []


@pytest.mark.parametrize("damage", ["missing", "extra", "order", "duplicate", "key", "grid"])
def test_dispatch_and_archive_are_complete_and_ordered(trial, damage):
    records, cases = trial
    lines = _stderr(records).splitlines()
    if damage == "missing":
        del lines[-1]
    elif damage == "extra":
        lines += lines[:3]
    elif damage == "order":
        lines[0], lines[1] = lines[1], lines[0]
    elif damage == "duplicate":
        lines[5] = lines[2]
    elif damage == "key":
        lines[2] = lines[2].replace("{", '{"seat": 0,', 1)
    else:
        cases[-1] = cases[0]
    with pytest.raises(ValueError):
        refresh.verify("\n".join(lines), cases)


@pytest.mark.parametrize("path,value", [
    ("seat", False), ("decision", 7), ("same_summary", False), ("same_final", True),
    ("changed_decisions", []), ("original.run.coverage.turns", 2), ("original.run.ttm.score.0", 3),
    ("original.events.0.queues", [{}]), ("original.reports.2.ledger.0.status", "unoffered"),
    ("original.run.settings.extra", False), ("refresh.run.key.opp", "Random"),
    ("refresh.run.guard.offset", 0), ("refresh.run.refreshed.view", "b"*64),
    ("refresh.run.refreshed.proposal.0.action.item.unit", "builder"),
    ("refresh.run.effect.after.queue", []), ("refresh.run.effect.log", []),
    ("refresh.events.0.before.visible", "c"*64), ("refresh.events.1.order_offset", 10),
    ("refresh.events.0.menu.1.to", [4, 6]), ("refresh.events.9.turn", 3),
    ("refresh.events.7.parent", False), ("refresh.run.effect.owned", [5, 6]),
    ("refresh.reports.1.ledger.5.status", "exact"), ("refresh.reports.1.ai_clones", 1),
    ("refresh.reports.1.attempts.5.selection.plan", 1), ("refresh.reports.0.plans", 2),
    ("refresh.terminal.after.log", "fnv1a64:0000000000000000"),
    ("refresh.terminal.cause", "finished"), ("refresh.run.end_cause", "finished"),
])
def test_reject_detached_history_or_summary(trial, path, value):
    records, cases = trial
    target = records[0]
    *keys, field = path.split(".")
    for k in keys:
        target = target[int(k) if k.isdecimal() else k]
    field = int(field) if field.isdecimal() else field
    assert not causes.same(target[field], value)
    target[field] = value
    with pytest.raises(ValueError):
        refresh.verify(_stderr(records), cases)


@pytest.mark.parametrize("fault", ["prefix", "guard", "original", "immediate", "deferred", "tail", "log"])
def test_reject_corruption_even_if_both_arms_or_their_counters_agree(trial, fault):
    records, cases = trial
    record = records[0]
    if fault == "prefix":
        for side in ("original", "refresh"):
            record[side]["events"][0]["menu"].reverse()
    elif fault == "guard":
        for side in ("original", "refresh"):
            record[side]["run"]["guard"]["ledger_prefix"] = []
    elif fault == "original":
        case, = [c for c in cases if c["row"]["variant"] == "M-V-0-checkpoint"
                 and c["row"]["key"]["seed"] == 100123 and c["row"]["key"]["seat"] == 0]
        case["events"][-4]["after"]["game"] = "fnv1a64:0000000000000011"
    elif fault == "tail":
        record["changed_decisions"].pop()
    elif fault == "log":
        events = record["refresh"]["events"]
        events[7]["after"]["log"] = events[8]["before"]["log"] = events[7]["before"]["log"]
    else:
        history = records[0 if fault == "immediate" else 3]["refresh"]
        queued, = [e for e in history["events"] if e["queues"] and e["queues"][0]["before"] == []]
        queued["queues"] = []
    with pytest.raises(ValueError):
        refresh.verify(_stderr(records), cases)
