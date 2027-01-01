"""Reconcile the registered Scout-only and purchase continuations with Accord."""
from itertools import product

from . import accord, choice, continuation, deployment as d, earned, purchase_steps
from .causes import decode, require, same

TAG = "av2_purchase case "
DECISIONS = (("blocked", 57), ("blocked", 58), ("open", 57))
SETTINGS = tuple(product((3, 7), ("V0", "V1")))
CUT = (1, 3)


def extract(log):
    lines = [line for line in log.splitlines() if "av2_purchase " in line]
    require(len(lines) == len(d.KEYS) and all(line.startswith(TAG) for line in lines),
            "missing or extra purchase markers")
    return "".join(line + "\n" for line in lines)


def _matched(scout, full):
    """Compare inputs through the purchase site, never subsequent replan menus."""
    require(not any(s["selection"]["plan"] == 1 and not s["selection"]["synthetic"]
                    and s["selection"]["offset"] > 4 for s in scout["steps"]),
            "Scout-only released an extra order")
    for field in ("steps", "payments", "proofs"):
        require(same(scout[field][:5], full[field][:5]), "different paths through production")
    for field in ("before", "menu"):
        require(same([s[field] for s in scout["steps"][5:6]],
                     [s[field] for s in full["steps"][5:6]]), "different choice after production")


def _forecast(rows):
    controls = [r for r in rows if r["arm"] != "full"]
    treated = [r for r in rows if r["arm"] != "stop"]
    plots = [r for r in rows if r["arm"] == "full" and r["turn"] == 57]
    builders = [r for r in rows if r["arm"] == "full" and r["turn"] == 58]
    return dict(scout_queued=len(treated) == 24 and all(r["scout_queued"] for r in treated),
                offered=len(treated) == 24 and all(r["offered"] is True for r in treated),
                plots=len(plots) == 8 and all(r["plot"] and r["debit"] == 25 for r in plots),
                builders=len(builders) == 4 and all(r["birth"] is not None and r["debit"] == 108
                                                    for r in builders),
                unpaid_controls=len(controls) == 24 and all(r["debit"] == 0 and r["later_paid"] == 0
                                                             for r in controls),
                no_later_payment=len(rows) == 36 and all(r["later_paid"] == 0 for r in rows))


def _menu_change(run, score):
    if not score["post_scout_menu"]:
        return None
    steps, i = run["steps"], score["scout_step"]
    before, after = steps[i]["menu"], steps[i+1]["menu"]
    return dict(before=len(before), after=len(after), removed=[a for a in before if a not in after],
                added=[a for a in after if a not in before],
                stable_order=same([a for a in before if a in after], [a for a in after if a in before]))


def _arm(key, arm, run, control, state, orders, public):
    require(same([run["mask"], run["variant"]], [key["mask"], key["variant"]]),
            "wrong mask or budget")
    cut = None if arm == "stop" else CUT
    base = {k: v for k, v in run.items() if k not in ("mask", "proofs")}
    result = earned._turn(base, state, key["seat"], "expanded", key["variant"], orders, after_peace=cut)
    accord._audit_steps(run, key["seat"], public)
    score = purchase_steps.analyze(control, run)
    r = run["report"]
    require((score["plan"], score["offset"]) == CUT and score["refusal_step"] == 3,
            "different initial peace interruption")
    # A second plan can repeat the peace proposal. A recorded refusal masks
    # that request even if it would have been eligible on the redacted board.
    peace = r["ledger"][3]["action"]
    for entry in r["ledger"][4:]:
        if same(entry["action"], peace):
            require(entry["status"] in ("prevented", "advanced", "cancelled"), "unmasked repeated peace")
    offered = score["purchase_index_after"] is not None if score["post_scout_menu"] else None
    row = dict(key, arm=arm, attempts=len(run["steps"]), plans=r["plans"],
               refusals=sum(s["refused"] for s in run["steps"]), commits=r["commits"],
               rollbacks=r["rollbacks"], scout_queued=score["scout_queued"], offered=offered,
               submitted=score["purchase_step"] is not None, debit=score["debit"],
               birth=score["birth"], plot=score["plot"] is not None,
               later_paid=sum(not x["refused"] for x in score["later_purchases"]))
    details = dict(result, score=score, menu=_menu_change(run, score), ledger=r["ledger"],
                   cancelled=r["cancelled"], prevented=r["prevented"],
                   stops=[continuation._stop(r["ledger"], p, cut) for p in range(1, r["plans"]+1)])
    return row, details


def _verify(text):
    require(extract(text) == text, "unrelated or incomplete purchase log")
    assignments, rows = [], []
    for line, opening, old, who in zip(text.splitlines(), accord.anchors(), continuation.controls(),
                                       d.KEYS, strict=True):
        case = decode(line[len(TAG):])
        d._fields(case, "seed seat trials")
        require(all(same([x["seed"], x["seat"]], list(who)) for x in (case, opening, old))
                and type(case["trials"]) is list, "changed purchase assignment")
        if who != (100123, 0):
            require(not case["trials"], "unexpected treatment on another opening")
            continue
        trials = iter(case["trials"])
        for branch, turn in DECISIONS:
            anchor, = [b for b in opening["branches"] if b["branch"] == branch]
            history, = [b for b in old["branches"] if b["branch"] == branch]
            decision, = [x for x in history["decisions"] if x["turn"] == turn]
            pending, = [x for x in anchor["search"]["observations"] if x["state"]["turn"] == turn]
            state = pending["state"]
            orders = choice._check_frame(pending["frame"], state["gold"])
            public = {}
            for mask, variant in SETTINGS:
                trial = next(trials, None)
                d._fields(trial, "branch turn mask variant scout full")
                key = dict(seed=who[0], seat=who[1], branch=branch, turn=turn, mask=mask, variant=variant)
                require(all(same(trial[k], key[k]) for k in ("branch", "turn", "mask", "variant")),
                        "misordered purchase decision")
                control = decision["trials"][2*mask + int(variant[1])]
                _matched(trial["scout"], trial["full"])
                details = dict(key, view=state["view"])
                for arm, run in (("stop", control), ("scout", trial["scout"]), ("full", trial["full"])):
                    row, details[arm] = _arm(key, arm, run, control, state, orders, public)
                    rows.append(row)
                assignments.append(details)
        require(list(trials) == [], "extra purchase trials")
    require(len(assignments) == 12 and len(rows) == 36, "incomplete purchase panel")
    return dict(scope="engineering", promotion="HOLD", accord_sha256=continuation.ACCORD,
                earned_sha256=accord.COMMITMENT, assignments=assignments, rows=rows, forecast=_forecast(rows))


def verify(text):
    """Authenticate the containing log separately before interpreting the excerpt."""
    try:
        return _verify(text)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError(f"malformed purchase comparison ({exc})") from exc
