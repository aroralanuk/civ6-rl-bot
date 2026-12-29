"""Compare two already validated V trials on the same starting board."""
import json


_BITS = {"dedication": 1, "peace": 2, "pantheon": 4, "budget": 0}


def _same(a, b):
    # Python equality conflates booleans and numbers in JSON snapshots.
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(b, sort_keys=True, allow_nan=False)


def _switch_bit(left, right, switch):
    a, b = left.get("mask"), right.get("mask")
    variants = left.get("variant"), right.get("variant")
    if switch not in _BITS or not all(type(mask) is int and 0 <= mask < 8 for mask in (a, b)):
        raise ValueError("invalid switch or mask")
    bit = _BITS[switch]
    if bit:
        if a & bit or b != (a | bit) or variants not in (("V0", "V0"), ("V1", "V1")):
            raise ValueError("expected one new offer family at fixed budget")
    elif a != b or variants != ("V0", "V1"):
        raise ValueError("expected V0 to V1 at fixed mask")
    return bit


def _family(action):
    kind = action["type"]
    if kind == "choose_dedication":
        return _BITS["dedication"]
    if kind == "propose_deal" and action.get("peace") is True:
        return _BITS["peace"]
    if kind == "choose_pantheon":
        return _BITS["pantheon"]
    return 0


def _additions(left, right, bit, order):
    # An automatic EndTurn is the sole candidate, submitted without an index.
    original = left.get("menu", [left["action"]])
    offered = right.get("menu", [right["action"]])
    retained, added = [], []
    previous = 0
    for index, action in enumerate(offered):
        family = _family(action)
        if family < previous:
            raise ValueError(f"misordered optional offers at order {order}")
        previous = family
        if bit and family == bit:
            added.append(dict(order=order, index=index, action=action))
        else:
            retained.append(action)
    if not _same(original, retained):
        raise ValueError(f"another offer changed at order {order}")
    return added


def _submission(step):
    selection = step.get("selection")
    source, index = "automatic", None
    if selection is not None:
        source = "synthetic" if selection["synthetic"] else "planner"
        index = selection["index"]
    return dict(action=step["action"], refused=step["refused"], source=source, index=index)


def compare(left, right, switch):
    """Count matching physical orders, keeping the first source change separate.

    Order and menu positions are zero-based. The menu facing the first unequal
    order still belongs to the common history. Nothing after it is compared.
    An index of None denotes an automatic order. A shifted index alone changes
    neither the source nor the physical order.
    """
    bit = _switch_bit(left, right, switch)
    paths = [t["steps"] + t["automatic"] for t in (left, right)]
    result = dict(common=0, added=[], first_source=None, split=None)
    for order, (a, b) in enumerate(zip(*paths, strict=True)):
        if not _same(a["before"], b["before"]):
            raise ValueError(f"unmatched board before order {order}")
        result["added"].extend(_additions(a, b, bit, order))
        x, y = _submission(a), _submission(b)
        if x["source"] != y["source"] and result["first_source"] is None:
            result["first_source"] = dict(order=order, left=x, right=y)
        if not _same(a["action"], b["action"]):
            result["split"] = dict(order=order, left=x, right=y)
            break
        if a["refused"] != b["refused"] or not _same(a["after"], b["after"]):
            raise ValueError(f"changed outcome at common order {order}")
        result["common"] += 1
    return result
