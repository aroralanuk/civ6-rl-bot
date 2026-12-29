"""Describe choices after a verified unit purchase and before its first movement.

The destination comes from the corresponding proposal. Report what the true
newborn could select at each recorded menu, without assuming that an offer would
survive an intervening action. This is a descriptive follow-up to the forecast.
"""
import csv
from io import StringIO
import json


FIELDS = """seed seat branch turn mask variant payment_step purchase_plan city kind birth
requested_actor requested_kind goal request_status step selected index refused synthetic
origin movement_points moves other_actors direct_index endpoint_index scout_index
submitted_direct""".split()


def observe(step, uid, seat, kind, city, goal):
    live, = [u for u in step["before"]["units"] if u["id"] == uid]
    if (live["owner"], live["kind"]) != (seat, kind):
        raise ValueError("changed paid unit")
    menu = step["menu"]

    def index(action):
        return menu.index(action) if action in menu else None

    direct = dict(type="move", unit=uid, to=goal)
    endpoint = dict(direct, type="move_to")
    scout = dict(type="produce", city=city, item=dict(unit="scout"))
    steps = [a for a in menu if a["type"] == "move"]
    return dict(origin=live["pos"], movement_points=live["moves"],
                moves=sum(a["unit"] == uid for a in steps),
                other_actors=sum(a["unit"] != uid and a["to"] == goal for a in steps),
                direct_index=index(direct), endpoint_index=index(endpoint), scout_index=index(scout),
                submitted_direct=step["action"] == direct)


def _windows(run, seat):
    for i, proof in enumerate(run["payments"]):
        if not proof or proof["birth"] is None:
            continue
        uid = proof["birth"]
        buy = run["steps"][i]
        city, kind = proof["city"], buy["action"]["unit"]
        plan, offset = (buy["selection"][k] for k in ("plan", "offset"))
        # Each paid unit in these records was the sole new unit in that
        # proposal before the movement. The projection starts at 2**20.
        # Never match that number to an actual actor by numeric equality.
        ledger = [e for e in run["report"]["ledger"] if e["plan"] == plan]
        candidates = [e for e in ledger if e["offset"] > offset
                      and e["action"]["type"] in ("move", "move_to")
                      and e["action"]["unit"] >= 1 << 20]
        first = candidates[0] if candidates else None
        action = first["action"] if first else {}
        goal = action.get("to")
        if first:
            creations = [e for e in ledger if e["offset"] < first["offset"]
                         and e["action"]["type"] in ("buy", "choose_pantheon", "found_city")]
            if len(creations) != 1 or creations[0]["offset"] != offset or action["unit"] != 1 << 20:
                raise ValueError("ambiguous projected mover")
        key = dict(payment_step=i, purchase_plan=plan, city=city, kind=kind, birth=uid,
                   requested_actor=action.get("unit"), requested_kind=action.get("type"),
                   goal=goal, request_status=first["status"] if first else None)
        for j in range(i + 1, len(run["steps"])):
            step = run["steps"][j]
            selected, choice = step["action"], step["selection"]
            yield dict(key, step=j, selected=selected["type"], index=choice["index"],
                       refused=step["refused"], synthetic=choice["synthetic"],
                       **observe(step, uid, seat, kind, city, goal))
            if selected["type"] in ("move", "move_to") and selected["unit"] == uid:
                break


def render(text):
    """Consume only after the caller checks the complete primary comparison."""
    output = StringIO()
    table = csv.DictWriter(output, FIELDS, lineterminator="\n")
    table.writeheader()
    for line in text.splitlines():
        row = json.loads(line.removeprefix("av2_accord case "))
        for branch in row["branches"]:
            for decision in branch["decisions"]:
                for run in decision["trials"]:
                    key = dict(seed=row["seed"], seat=row["seat"], branch=branch["branch"],
                               turn=decision["turn"], mask=run["mask"], variant=run["variant"])
                    for event in _windows(run, row["seat"]):
                        table.writerow(dict(key, **event))
    return output.getvalue()
