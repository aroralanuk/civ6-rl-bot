"""Reconcile optional requests after the signed Accord trial checks."""
import json
from operator import itemgetter


_OPTIONAL = {"choose_dedication", "choose_pantheon", "propose_deal"}
_request = itemgetter("plan", "offset")


def check(run) -> None:
    """Reject inconsistent repeat prevention within one raw trial."""
    steps = run["steps"]
    refused, failed = set(), set()
    pos = 0
    for entry in run["report"]["ledger"]:
        # A MoveTo can consume several indices. A declined request consumes
        # none and sees the same offer as the next index, even across plans.
        request = _request(entry)
        start = pos
        while pos < len(steps) and _request(steps[pos]["selection"]) == request:
            pos += 1

        action, status = entry["action"], entry["status"]
        if action["type"] not in _OPTIONAL:
            continue
        submitted = start < pos
        if not submitted and status not in ("prevented", "mandatory", "unoffered"):
            # The frame stopped before execute(), e.g. a cancelled suffix,
            # an automatic advance, or a failed pre-submission binding check.
            continue
        if start == len(steps):
            raise ValueError(f"no pending observation for request {request}")

        step = steps[start]
        before = step["before"]
        order = (before["turn"], json.dumps(action, sort_keys=True, allow_nan=False))
        context = (before["view"], order)
        blocked = order in refused or context in failed
        if blocked != (status == "prevented"):
            reason = "expected prevented" if blocked else "no matching refusal or failure"
            raise ValueError(f"{action['type']} request {request} reports {status} ({reason})")

        if submitted and step["refused"]:
            refused.add(order)
        if status not in ("exact", "prevented"):
            failed.add(context)
