"""Verify the five serial engineering refresh pairs after dispatch. No simulator or custody operations."""
from collections import Counter
from itertools import product, zip_longest
import re

from . import boundary, causes, gates, interventions as iv, menu_trials, screen_receipts, turn_receipts
from .causes import require, same, uint

REPORT = causes.ROOT / "results/action_v2/screen-receipts-394fdab/report.json"
IDENTITY = "seed seat budget turn decision"
EVENT = "decision turn seat source before after action refused error status order_offset queues"
REPORT_FIELDS = "turn plans ai_clones commits rollbacks ledger attempts"
END = {"type": "end_turn"}


def _pick(row, names):
    return {k: row[k] for k in names.split()}


def _original(history, case):
    """Project the audited V stream onto exactly the fields in av2_refresh.rs::History."""
    events, reports, terminals = [], [], []
    for e in case["events"]:
        if e["arm"] != "V":
            continue
        if e["status"] == "teacher_turn":
            reports.append(_pick(causes.fields(e)["executor"][1], REPORT_FIELDS))
        elif e["status"] == "terminal":
            terminals.append(dict(_pick(e, "decision turn after"), cause=e["end_cause"]))
        else:
            event = _pick(e, EVENT)
            if e["index"] is not None:
                event.update(_pick(e, "index plan parent"), menu=iv.menu(e))
            events.append(event)
    row, run = case["row"], history["run"]
    require(same(history["events"], events) and same(history["reports"], reports)
            and same([history["terminal"]], terminals)
            and same(_pick(run, "ttm coverage"), _pick(row, "ttm coverage"))
            and run["end_cause"] == row["ttm_detail"]["end_cause"]
            and run["refreshed"] is None, "original differs from the audited V history")


def _path(history, anchor, treatment):
    """Join all indexed attempts, including refusals and synthetic choices, to their reports."""
    run, events = history["run"], history["events"]
    seat, turn, budget = anchor["seat"], anchor["turn"], anchor["budget"]
    reports = causes.unique((r["turn"], r) for r in history["reports"])
    for t, r in reports.items():
        limit = 1 + budget + int(treatment and t == turn)
        n = r["plans"]
        require(uint(t) and 1 <= t <= 3 and uint(n) and 1 <= n <= limit and same(n, r["ai_clones"])
                and uint(r["commits"]) and r["commits"] <= 1 and same(r["rollbacks"], n - r["commits"]),
                "invalid planning budget")
    prior, choices, orders, refusals = run["initial"], [], Counter(), []
    expected = ((1, 0),)
    for e in events:
        t, actor, action = e["turn"], e["seat"], e["action"]
        require(uint(t) and t <= 3 and uint(actor) and (t, actor) in expected
                and same(e["before"], prior) and turn_receipts._stamp(e["after"])
                and same(e["decision"], len(choices)), "disconnected refresh path")
        prior = e["after"]
        # A player change may visit Free Cities before the turn wraps.
        if actor == seat and (e["refused"] or action != END):
            expected = ((t, seat),)
        elif actor == 0:
            expected = ((t, 1),)
        elif actor == 1:
            expected = ((t, 2), (t+1, 0))
        else:
            expected = ((t+1, 0),)
        if actor != seat:
            require(e["source"] == "ai_log" and e["status"] == "ai_batch" and "index" not in e
                    and action is e["refused"] is e["error"] is None and prior["log"] != e["before"]["log"],
                    "wrong AI batch")
            continue
        fail = e["refused"]
        require(type(fail) is bool and same(e["order_offset"], orders[t])
                and fail == (e["error"] is not None), "invalid order or issuer")
        if fail:
            require(isinstance(e["error"], str) and e["error"] and same(e["before"], e["after"])
                    and not e["queues"], "invalid refusal")
            refusals.append([t, action])
        elif len(choices) >= anchor["decision"]:
            # History passed through serde_json::Value, which reorders action fields.
            order = [seat, screen_receipts._replay_action(action)]
            require(boundary.log_after(e["before"]["log"], [order]) == prior["log"], "wrong applied log")
        if "index" not in e:
            require(e["source"] == "automatic" and e["status"] == "applied" and not fail,
                    "unindexed learner action")
            continue
        i, menu, plan = e["index"], e["menu"], e["plan"]
        require(e["source"] in ("learner_attempt", "fallback") and isinstance(menu, list)
                and uint(i) and i < len(menu) <= 512
                and same(menu[i], action) and uint(plan) and 1 <= plan <= reports[t]["plans"]
                and uint(e["parent"]), "invalid choice or menu")
        selection = dict(plan=plan, index=i, offset=e["parent"], prefix_len=len(menu),
                         synthetic=e["source"] == "fallback", expansion=e["status"].startswith("expansion_"))
        status = ("expansion_" if selection["expansion"] else "") + ("refused" if fail else "applied")
        attempt = dict(selection=selection, action=action, refused=fail)
        require(e["status"] == status and same(reports[t]["attempts"][orders[t]], attempt), "detached attempt")
        orders[t] += 1
        choices.append(e)
    require(list(reports) == sorted(orders) and all(len(r["attempts"]) == orders[t] for t, r in reports.items())
            and same(_pick(run["coverage"], "decisions turns refusals"),
                     dict(decisions=len(choices), turns=len(reports), refusals=refusals)), "missing attempts")
    gates._validate_arm(run["ttm"], seat, 3, "ttm")
    require(same(history["terminal"], dict(turn=4, decision=len(choices), cause="turn_cap", after=run["final"]))
            and (4, 0) in expected and run["end_cause"] == "turn_cap" and run["ttm"]["turn"] == 4
            and turn_receipts._stamp(run["final"]) and prior["log"] == run["final"]["log"],
            "detached terminal")
    return choices, reports


def _frame(frame, reports, turn, plan):
    entries = iv.proposal(reports, turn, plan)
    require(same([(e["plan"], e["offset"]) for e in entries], [(plan, i) for i in range(len(entries))])
            and same([e["action"] for e in entries], [r["action"] for r in frame["proposal"]])
            and all(r["target"] is None or uint(r["target"]) for r in frame["proposal"])
            and len(entries) <= 256 and type(frame["overflow"]) is bool
            and (not frame["overflow"] or len(entries) == 256), "proposal differs from dispositions")
    return entries


def _guard(history, anchor, choices, reports, treatment):
    run, d, turn = history["run"], anchor["decision"], anchor["turn"]
    seat, city, last = anchor["seat"], anchor["city"], anchor["budget"] + 1
    guard, report = run["guard"], reports[turn]
    found, move, choice = choices[d-2:d+1]
    menu = [END] + [dict(type="produce", city=city, item=dict(unit=u))
                    for u in ("builder", "scout", "slinger", "warrior")]
    require(found["action"]["type"] == "found_city" and move["action"]["type"] == "move"
            and all(e["turn"] == turn and e["plan"] == last and not e["refused"] for e in (found, move))
            and same(causes.fields(found, "queues")[str(city)], (None, [])) and menu[2] in move["menu"]
            and same(choice["before"], anchor["before"]) and same(choice["menu"], menu)
            and choice["turn"] == turn and choice["plan"] == report["plans"] == last + treatment,
            "wrong founding prefix or split decision")
    offset = guard["offset"]
    end = _frame(guard, reports, turn, last)[offset]
    require(uint(offset) and same(_pick(guard, "turn decision plan menu city owner queue"),
            dict(turn=turn, decision=d, plan=last, menu=menu, city=city, owner=seat, queue=[]))
            and re.fullmatch("[0-9a-f]{64}", guard["view"]) and end["action"] == END
            and same(report["ledger"][:report["ledger"].index(end)], guard["ledger_prefix"])
            and end["status"] == ("production_opened" if treatment else anchor["v_status"]),
            "wrong exhausted guard or ledger prefix")
    if not treatment:
        require(choice["source"] == "learner_attempt" and choice["parent"] == offset
                and choice["index"] == 0 and not choice["refused"], "missing original EndTurn")
        return end["status"]
    fresh = run["refreshed"]
    require(same(_pick(fresh, "turn decision view menu plan"),
                 dict(_pick(guard, "turn decision view menu"), plan=last+1)), "changed refresh input")
    entries = _frame(fresh, reports, turn, last+1)
    if choice["source"] == "fallback":
        entry = report["ledger"][choice["parent"]]
        require(choice["index"] == 0 and not choice["refused"] and same(entry, dict(
            status="synthetic", action=END, plan=last+1, offset=choice["parent"])), "wrong fallback")
    else:
        entry = entries[choice["parent"]]
        allowed = {"refused"} if choice["refused"] else turn_receipts.APPLIED
        require(same(entry["action"], choice["action"]) and entry["status"] in allowed,
                "selection outside refreshed proposal")
    return entry["status"]


def _outcome(history, choice, suffix):
    """The first actual enqueue for the founded city matters, even when it happens later."""
    run, action = history["run"], choice["action"]
    city, seat, turn = run["guard"]["city"], choice["seat"], choice["turn"]
    before = dict(current=seat, turn=turn, owner=seat, queue=[])
    after, log = before, []
    if not choice["refused"]:
        log = [[seat, action]]
        if action == END:
            successor = suffix[1] if len(suffix) > 1 else dict(turn=4, seat=0)
            after = dict(before, turn=successor["turn"], current=successor["seat"])
        else:
            after = dict(before, queue=[action["item"]])
    require(same(run["effect"], dict(city=city, owned=[city], before=before, after=after, log=log)),
            "wrong immediate application effect")
    result = dict(_pick(choice, "plan source index action refused after"), decisions=run["coverage"]["decisions"],
                  queue="absent", queue_turn=None, queue_decision=None, queued=None, **_pick(run, "final ttm"))
    for event in suffix:
        a = event["action"]
        delta = causes.fields(event, "queues").get(str(city))
        if a and a["type"] == "produce" and same(a["city"], city) and not event["refused"]:
            require(event["source"] == "learner_attempt" and same(delta, ([], [a["item"]])), "missing queue effect")
            result.update(queue="now" if event is choice else "deferred", queued=a["item"],
                          queue_turn=event["turn"], queue_decision=event["decision"])
            break
        require(delta is None, "unexplained queue change")
    return result


def _pair(record, case, anchor):
    old, new = record["original"], record["refresh"]
    row, d = case["row"], anchor["decision"]
    _original(old, case)
    require(same(_pick(old["run"], "guard initial"), _pick(new["run"], "guard initial"))
            and same(old["run"]["initial"], old["events"][0]["before"]), "different starts or guards")
    result = dict(_pick(anchor, IDENTITY + " city before"), guard=_pick(old["run"]["guard"], "view offset"))
    paths, prefixes = [], []
    for arm, h in (("original", old), ("refresh", new)):
        run = h["run"]
        require(run["arm"] == arm and same(_pick(run, "key variant"), _pick(row, "key variant"))
                and same(run["settings"], dict(mode="V", extra=anchor["budget"], fresh_per_turn=False)),
                "wrong arm or treatment settings")
        choices, reports = _path(h, anchor, arm == "refresh")
        disposition = _guard(h, anchor, choices, reports, arm == "refresh")
        start = h["events"].index(choices[d])
        prefixes.append((h["events"][:start], h["reports"][:list(reports).index(anchor["turn"])]))
        result[arm] = dict(_outcome(h, choices[d], h["events"][start:]), disposition=disposition)
        paths.append([_pick(e, "turn index action refused") for e in choices])
    require(same(*prefixes), "changed history before guard")
    result["refresh"]["proposal"] = new["run"]["refreshed"]["proposal"]
    # Positional comparisons after the first difference include both unmatched tails.
    changed = [i for i, (a, b) in enumerate(zip_longest(*paths)) if not same(a, b)]
    comparison = dict(changed_decisions=changed, same_final=same(old["run"]["final"], new["run"]["final"]),
                      same_summary=same(old["run"]["ttm"], new["run"]["ttm"]))
    require(same(comparison, _pick(record, "changed_decisions same_final same_summary")), "wrong pair comparison")
    return dict(result, **comparison)


def verify(stderr: str, cases) -> dict:
    """Accept separate Rust stderr and all 36 already-audited M case dictionaries."""
    try:
        grid = {}
        for case in cases:
            row = case["row"]
            key, name = row["key"], row["variant"]
            seed, seat = key["seed"], key["seat"]
            ident = name, seed, seat
            require(ident not in grid and row["executor"] == name[2] and uint(seed) and uint(seat)
                    and same(key, dict(menu_trials.engineering_key(seat), seed=seed)), "wrong M control")
            grid[ident] = case
        require(grid.keys() == set(product(iv.VARIANTS, iv.SEEDS, range(2))), "incomplete M grid")
        # The public report is grouped by budget. The test reserves by map, seat, then budget.
        anchors = sorted(causes.read(REPORT)["planners"]["splits"], key=lambda a: (a["seed"], a["seat"], a["budget"]))
        lines, rows = stderr.splitlines(), []
        require(len(lines) == 15 and len(anchors) == 5, "expected five original/refresh pairs")
        for i, anchor in enumerate(anchors):
            seed, seat, budget, turn, decision = (anchor[k] for k in IDENTITY.split())
            starts = [f"av2_refresh start {seed} {arm} seat={seat} budget={budget} turn={turn} decision={decision}"
                      for arm in ("original", "refresh")]
            marker, line = "av2_refresh record ", lines[3*i+2]
            require(lines[3*i:3*i+2] == starts and line.startswith(marker + "{") and line.endswith("}"),
                    "wrong refresh markers")
            record = causes.decode(line[len(marker):])
            require(same(_pick(record, IDENTITY), _pick(anchor, IDENTITY)), "misordered refresh pair")
            rows.append(_pair(record, grid[f"M-V-{budget}-checkpoint", seed, seat], anchor))
    except (AttributeError, IndexError, KeyError, TypeError, OverflowError) as error:
        raise ValueError("malformed refresh evidence") from error
    counts = {k: sum(row[k] for row in rows) for k in ("same_final", "same_summary")}
    counts["changed_at_guard"] = sum(row["decision"] in row["changed_decisions"] for row in rows)
    for arm in ("original", "refresh"):
        counts[arm] = {q: sum(r[arm]["queue"] == q for r in rows) for q in ("now", "deferred", "absent")}
    return dict(scope="engineering", promotion="HOLD", starts=10, cases=rows, counts=counts)
