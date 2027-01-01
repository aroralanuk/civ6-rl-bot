"""Retrospective public-observation check on the older Accord experiment.

The predicate reads through the refreshed menu only. It identifies a chance
to reconsider the next production request. The caller still needs the actual
queue, cap, capture priority, target, refusal mask and all normal step checks.
"""


def _frame(trial, plan):
    return [r for r in trial["report"]["ledger"] if r["plan"] == plan and r["status"] != "synthetic"]


def can_recheck(trial, seat, index):
    """For authenticated duel records, is a production request worth rechecking?"""
    steps = trial["steps"]
    if index < 0 or index + 1 >= len(steps):
        return False
    step, pending = steps[index:index + 2]
    selection = step["selection"]
    peace = dict(type="propose_deal", player=1-seat, peace=True, alliance=None,
                 friendship=False, open_borders=False, give_gold=0., request_gold=0.)
    if (step["refused"] is not True or selection["synthetic"] or selection["expansion"]
            or step["action"] != peace or step["menu"][selection["index"]] != peace):
        return False
    before = step["before"]
    if not all(s["current"] == seat and s["turn"] == before["turn"] and s["view"] == before["view"]
               for s in (before, step["after"], pending["before"])):
        return False
    proof = trial["proofs"][index]["effect"]
    # Bilateral war status is public. The effect record's global deal IDs
    # are not a player input. Only the retrospective audit inspects them.
    if not all(proof[side]["at_war"] for side in ("before", "after")):
        return False
    menu = pending["menu"]
    if (not menu or menu[0] != {"type": "end_turn"} or step["menu"].count(peace) != 1
            or menu != [a for a in step["menu"] if a != peace]):
        return False
    frame = _frame(trial, selection["plan"])
    i = selection["offset"]
    if (i + 1 >= len(frame) or frame[i]["status"] != "refused" or frame[i]["action"] != peace
            or frame[i+1]["offset"] != i+1):
        return False
    action = frame[i+1]["action"]
    return (action["type"] == "produce" and menu.count(action) == 1
            and pending["before"]["cities"][str(action["city"])][0] == seat)


def audit(cases):
    """Join each actual peace submission to the otherwise identical no-offer setting."""
    examples = []
    trials = decisions = 0
    eligible_decisions = set()
    for case in cases:
        for branch in case["branches"]:
            for decision in branch["decisions"]:
                decisions += 1
                group = {(t["mask"], t["variant"]): t for t in decision["trials"]}
                trials += len(group)
                for (mask, budget), trial in group.items():
                    for i, step in enumerate(trial["steps"]):
                        if step["action"].get("peace") is not True:
                            continue
                        ok = can_recheck(trial, case["seat"], i)
                        plan, offset = (step["selection"][k] for k in ("plan", "offset"))
                        key = case["seed"], case["seat"], branch["branch"], decision["turn"]
                        if ok:
                            eligible_decisions.add(key)
                        control = group[mask & ~2, budget]
                        # The suppressed proposal consumes no decision in the control.
                        pending, other = trial["steps"][i+1], control["steps"][i]
                        frame, alt = _frame(trial, plan), _frame(control, plan)
                        proof = trial["proofs"][i]["effect"]
                        examples.append(dict(seed=key[0], seat=key[1], branch=key[2], turn=key[3],
                            mask=mask, variant=budget, step=i, plan=plan, offset=offset,
                            refused=step["refused"], eligible=ok, alternative=alt[offset]["status"],
                            empty_deal_evidence=all(not proof[side]["pending_ids"] for side in ("before", "after")),
                            same_refreshed_menu=pending["menu"] == other["menu"],
                            same_view=pending["before"]["view"] == other["before"]["view"],
                            same_proposals=[r["action"] for r in frame] == [r["action"] for r in alt],
                            next_kind=frame[offset+2]["action"]["type"] if ok and offset+2 < len(frame) else None))
    return dict(trials=trials, decisions=decisions, submissions=len(examples),
                eligible=sum(row["eligible"] for row in examples),
                qualifying_decisions=len(eligible_decisions), examples=examples)
