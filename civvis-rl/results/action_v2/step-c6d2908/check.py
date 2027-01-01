"""Exercise the published engineering reader with local copies and a cancellation control."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
reader = runpy.run_path(str(HERE / "verify.py"))
study = reader["step_audit"]
require = reader["require"]


def main():
    text = gzip.decompress((HERE / "receipts.txt.gz").read_bytes()).decode()
    report = reader["public"](text)["comparison"]
    cases = [json.loads(line.removeprefix(study.TAG)) for line in text.splitlines()]

    def inspect():
        return study.verify("".join(study.TAG + json.dumps(row, allow_nan=False) + "\n" for row in cases))

    require(report == inspect(), "decoded observations changed")
    failures = {}

    def changed(label, obj, key, value):
        old = obj[key]
        require(old != value, f"identical test value for {label}")
        obj[key] = value
        try:
            inspect()
        except ValueError as exc:
            failures[label] = str(exc)
        else:
            raise ValueError(f"inconsistent evidence accepted for {label}")
        finally:
            obj[key] = old

    old = cases[1]["checks"]
    new, = cases[2]["checks"]
    changed("added assignment", cases[0], "checks", [new])
    changed("missing treatment", cases[2], "checks", [])
    changed("swapped budgets", cases[1], "checks", old[::-1])
    changed("wrong seat", cases[2], "seat", 1)
    changed("different offers", new, "mask", 3)
    changed("different decision", new, "turn", 52)
    changed("step without a refusal", old[0]["projection"], "step", old[1]["projection"]["step"])
    proof = old[1]["projection"]["step"]
    changed("earlier move substituted", old[1]["projection"], "step", old[2]["projection"]["step"])
    changed("wrong selection", proof["selection"], "index", -1)
    changed("wrong actor", proof["action"], "unit", 4)
    changed("unobserved origin", proof["before"], "view", "0" * 64)
    changed("missing pending observation", proof, "pending", None)
    changed("different first failure", proof, "first_failure", None)
    if proof["immediate"]["difference"] is not None:
        changed("different first differing field", proof["immediate"]["difference"], "field", "cities.fake")
        changed("new pending disagreement", proof["pending"], "difference", None)
    audit = new["projection"]
    trial = new["trial"]
    free, paid = audit["births"]
    changed("reversed births", audit, "births", [paid, free])
    changed("grant labelled as purchase", free["observed"][0], "id", 28)
    changed("stale second handle", paid["projected"][0], "id", 1048577)
    changed("invented free binding", free, "failure", None)
    changed("ignored sighting", old[0]["projection"], "births", [paid])
    changed("wrong purchase", trial["payments"][3], "birth", 27)
    changed("incomplete charge", trial["payments"][3], "debit", 80.)
    changed("missing peace refusal", trial["steps"][5], "refused", False)
    changed("false treaty", trial["proofs"][5]["effect"]["after"], "at_war", False)
    changed("false commit", trial["report"], "commits", 1)
    tail, = [e for e in trial["report"]["ledger"] if e["plan"] == 2 and e["offset"] == 5]
    changed("changed cancelled Builder request", tail["action"], "unit", 28)
    if audit["step"] is not None:
        changed("Builder instead of Settler", audit["step"]["action"], "unit", 27)
    # Replay the authenticated cancellation on both sides. The full comparison
    # must remain measurable when no follow-up order is submitted.
    original = deepcopy(new)
    new["trial"] = study.continuation.controls()[2]["branches"][0]["decisions"][0]["trials"][15]
    new["projection"]["step"] = None
    cancelled = inspect()
    require(not cancelled["forecast"]["births"] and not cancelled["assignments"][-1]["arrived"]
            and not cancelled["assignments"][-1]["scout_queued"], "cancellation scored as success")
    cases[2]["checks"] = [original]
    require(inspect() == report, "original observations changed")
    print(f"Rejected {len(failures)} inconsistent copies and retained the no-movement control.")


if __name__ == "__main__":
    main()
