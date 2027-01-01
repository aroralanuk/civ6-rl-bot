"""Check local copies of the four authenticated records. No simulator required."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
reader = runpy.run_path(str(HERE / "verify.py"))
study = reader["purchase_recheck"]
require = reader["require"]


def main():
    text = gzip.decompress((HERE / "receipts.txt.gz").read_bytes()).decode()
    report = reader["public"](text)["comparison"]
    cases = [json.loads(line.removeprefix(study.TAG)) for line in text.splitlines()]
    independent = runpy.run_path(str(HERE / "recount.py"))["recount"]

    def encode(data):
        return "".join(study.TAG + json.dumps(row, allow_nan=False) + "\n" for row in data)

    require(report == study.verify(encode(cases)), "changed decoded data")
    failures = {}

    def reject(name, edit, both=True):
        copy = deepcopy(cases)
        edit(copy[0]["trials"])
        changed = encode(copy)
        for check in [study.verify, independent] if both else [study.verify]:
            try:
                check(changed)
            except ValueError as exc:
                failures.setdefault(name, []).append(str(exc)[:144])
            else:
                raise ValueError(f"{check.__name__} accepted {name}")

    reject("missing assignment", lambda a: a.pop())
    reject("duplicated assignment", lambda a: a.append(a[-1]))
    reject("changed branch", lambda a: a[0].update(branch="open"))
    reject("incorrect budget", lambda a: a[1].update(variant="V0"))
    reject("unrecorded plan", lambda a: a[0]["full"]["report"].update(plans=2))
    reject("different initial offer", lambda a: a[0]["scout"]["steps"][3]["menu"].reverse())
    reject("different payment through refusal", lambda a: a[0]["full"]["payments"].__setitem__(3, {}))
    reject("changed peace", lambda a: a[0]["full"]["steps"][3].update(refused=False))
    reject("changed earlier proposal", lambda a: a[0]["full"]["report"]["ledger"][5]["action"].update(city=6))
    reject("incorrect checkpoint", lambda a: a[0]["full"]["report"].update(commits=1, rollbacks=0))
    for i, row in enumerate(report["assignments"]):
        if row["full"]["score"]["scout_step"] is not None:
            # Mutate both arms so the matched pair still agrees with itself.
            def replace_head(assignments):
                for arm in ("scout", "full"):
                    assignments[i][arm]["proofs"][4]["effect"]["before"] = {"unit": "builder"}
            reject(f"{i} prior production", replace_head)
        reject(f"{i} incorrect binding count", lambda a: a[i]["full"]["report"].update(
            bindings=a[i]["full"]["report"]["bindings"] + 1))
        reject(f"{i} incorrect rollback movement count", lambda a: a[i]["full"]["report"].update(
            forgotten_moves=a[i]["full"]["report"]["forgotten_moves"] + 1))
        full = row["full"]["score"]
        if full["purchase_step"] is None or not full["paid"]:
            continue
        k = full["purchase_step"]
        reject(f"{i} payment in Scout arm", lambda a: a[i].update(scout=a[i]["full"]))
        reject(f"{i} wrong debit", lambda a: a[i]["full"]["payments"][k].update(debit=0))
        reject(f"{i} wrong quote", lambda a: a[i]["full"]["payments"][k].update(price=1))
        reject(f"{i} changed menu", lambda a: a[i]["scout"]["steps"][k]["menu"].reverse())
        if full["birth"] is not None:
            reject(f"{i} wrong Builder", lambda a: a[i]["full"]["payments"][k].update(birth=1048576))
        else:
            reject(f"{i} plot not acquired", lambda a: a[i]["full"]["payments"][k]["plot"].update(
                owned_tiles=[False, False]))

    # Preserve an entirely negative outcome. It must not earn a single
    # payment or meet any of the positive recovery forecasts.
    controls = study.continuation.controls()[0]
    for trial in cases[0]["trials"]:
        branch, = [b for b in controls["branches"] if b["branch"] == trial["branch"]]
        decision, = [d for d in branch["decisions"] if d["turn"] == trial["turn"]]
        trial["scout"] = trial["full"] = decision["trials"][2*trial["mask"] + int(trial["variant"][1])]
    negative = study.verify(encode(cases))
    require(negative["rows"] == independent(encode(cases))
            and not any(r["debit"] or r["later_paid"] for r in negative["rows"])
            and not any(negative["forecast"][k] for k in ("scout_queued", "offered", "plots", "builders")),
            "false positive when all three arms stop")
    print(json.dumps(dict(rejected=len(failures), negative_rows=len(negative["rows"]),
                          checks=failures), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
