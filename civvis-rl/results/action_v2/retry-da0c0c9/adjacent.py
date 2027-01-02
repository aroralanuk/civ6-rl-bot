"""Post-protocol cross-check on two existing types of control. No further starts."""
import json


def match(new, old, index):
    """Compare the same physical action at the same cut with a first-plan continuation."""
    reference = old["steps"][index]
    source = reference["selection"]
    if source["plan"] != 1:
        raise ValueError("expected an original plan continuation")
    row = dict(source_offset=source["offset"], same_before=None, same_offer=None, same_effect=None)
    if index >= len(new["steps"]):
        return row
    step = new["steps"][index]
    selection = step["selection"]
    if (selection["plan"], selection["offset"]) != (2, 1):
        return row
    row["same_before"] = step["before"] == reference["before"]
    row["same_offer"] = (selection["index"] == source["index"]
                         and step["menu"] == reference["menu"] and step["action"] == reference["action"])
    row["same_effect"] = (step["refused"] == reference["refused"] and step["after"] == reference["after"]
                          and new["payments"][index] == old["payments"][index]
                          and new["proofs"][index] == old["proofs"][index])
    return row


def compare(retry, text):
    """Use only after retry.verify authenticated ordering, attempt types and proposal offsets."""
    decisions = {(branch["branch"], record["turn"]): record["trials"]
                 for branch in retry.continuation.controls()[0]["branches"]
                 for record in branch["decisions"]}
    pairs, unoffered = [], []
    for line, (branch, turn, mask, controls, _) in zip(text.splitlines(), retry._controls(), strict=True):
        arms = json.loads(line.removeprefix(retry.TAG))
        row = dict(branch=branch, turn=turn, mask=mask)
        for left, right in (("stop", "scout"), ("scout", "full")):
            index = len(controls[left]["steps"]) - 1
            measured = match(arms[left], controls[right], index)
            pairs.append(dict(row, fresh=left, earlier=right, **measured))

        # The historical V1 decision with the same options except for peace.
        no_offer = decisions[branch, turn][2 * (mask - 2) + 1]
        stop = controls["stop"]
        first, repeat = [next(e for e in no_offer["report"]["ledger"]
                              if (e["plan"], e["offset"]) == key) for key in ((1, 3), (2, 0))]
        prior, refused = no_offer["steps"][-1], stop["steps"][-1]
        if not (no_offer["mask"] == mask - 2 and no_offer["variant"] == "V1"
                and first["status"] == "unoffered" and repeat["status"] == "prevented"
                and first["action"] == repeat["action"] == stop["steps"][3]["action"]
                and prior["selection"]["synthetic"] and refused["selection"]["synthetic"]):
            raise ValueError("incorrect peace-disabled control")
        unoffered.append(dict(row, disabled=mask - 2,
                              same_before=prior["before"] == refused["before"],
                              same_menu=prior["menu"] == refused["menu"],
                              same_after=prior["after"] == refused["after"]))
    return dict(adjacent=pairs, unoffered=unoffered)


def tail(trial, score):
    """Describe literal visibility at the close, with the actual newborn as a separate lookup."""
    report = trial["report"]
    following = next((e for e in report["ledger"] if e["plan"] == 2 and e["offset"] == 2
                      and e["status"] != "synthetic"), None)
    record = dict(forgotten_moves=report["forgotten_moves"], action=None, status=None,
                  literal=None, paid_actor=None, same_destination=None)
    if not following:
        return record
    action = following["action"]
    record.update(action=action, status=following["status"])
    if trial["automatic"] or not trial["steps"][-1]["selection"]["synthetic"]:
        return record
    menu = trial["steps"][-1]["menu"]
    record["literal"] = [i for i, item in enumerate(menu) if item == action]
    if action["type"] == "move":
        record["same_destination"] = [[i, item["unit"]] for i, item in enumerate(menu)
                                      if item["type"] == "move" and item["to"] == action["to"]]
        if score["birth"] is not None:
            paid = dict(action, unit=score["birth"])
            record["paid_actor"] = [i for i, item in enumerate(menu) if item == paid]
    return record


def tails(retry, text, rows):
    out = []
    keys = iter(rows)
    for line in text.splitlines():
        case = json.loads(line.removeprefix(retry.TAG))
        for arm in retry.ARMS:
            score = next(keys)
            if (case["turn"], case["mask"], arm) != (score["turn"], score["mask"], score["arm"]):
                raise ValueError("changed retry order")
            out.append(dict(branch=score["branch"], turn=case["turn"], mask=case["mask"], arm=arm,
                            **tail(case[arm], score)))
    if next(keys, None) is not None:
        raise ValueError("unexpected additional assignment")
    return out
