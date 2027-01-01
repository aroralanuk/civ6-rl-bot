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
