"""Regression checks on temporary in-memory copies of the two released excerpts."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
reader = runpy.run_path(str(HERE / "verify.py"))
retry, founding, require = (reader[k] for k in ("retry", "founding", "require"))
recount = runpy.run_path(str(HERE / "recount.py"))["recount"]


def check():
    text, cities = (gzip.decompress((HERE / k).read_bytes()).decode()
                    for k in ("receipts.txt.gz", "founding.txt.gz"))
    report = reader["public"](text, cities)
    cases = [json.loads(line.removeprefix(retry.TAG)) for line in text.splitlines()]
    panels = [json.loads(line.removeprefix(founding.TAG)) for line in cities.splitlines()]

    def encode(module, rows):
        return "".join(module.TAG + json.dumps(row, allow_nan=False) + "\n" for row in rows)

    cities_copy = encode(founding, panels)
    comparison = founding.verify(cities_copy)
    paths = runpy.run_path(str(HERE / "paths.py"))["report"]
    comparison["paths"] = paths(founding, cities_copy, comparison["rows"])
    retry_copy = encode(retry, cases)
    rechecked = retry.verify(retry_copy)
    rechecked["tails"] = runpy.run_path(str(HERE / "adjacent.py"))["tails"](retry, retry_copy, rechecked["rows"])
    require(rechecked == report["comparison"]
            and comparison == report["founding"], "inconsistent round trip")
    failed = []

    def reject(label, change, *, city=False):
        rows = deepcopy(panels if city else cases)
        change(rows)
        module = founding if city else retry
        changed = encode(module, rows)
        for read in ([module.verify] if city else [module.verify, recount]):
            try:
                read(changed)
            except ValueError:
                pass
            else:
                raise ValueError(f"{read.__name__} accepted {label}")
        failed.append(label)

    reject("omitted trial", lambda rows: rows.pop())
    reject("mask substitution", lambda rows: rows[0].update(mask=1))
    reject("different origin", lambda rows: rows[0]["full"]["frames"][1].update(view="0" * 64))
    reject("changed target", lambda rows: rows[0]["stop"]["frames"][1]["requests"][1].update(target=1))
    reject("missing tail", lambda rows: rows[0]["scout"]["frames"][1]["requests"].pop())
    reject("changed overflow", lambda rows: rows[0]["stop"]["frames"][0].update(overflow=True))
    reject("no diplomatic refusal", lambda rows: rows[0]["scout"]["steps"][3].update(refused=False))
    reject("unjustified commit", lambda rows: rows[0]["full"]["report"].update(commits=1, rollbacks=1))
    reject("lost retry", lambda rows: rows[0]["stop"]["report"].update(prevented=0))
    reject("changed order count", lambda rows: rows[0]["full"]["report"].update(cancelled=100))
    for i, row in enumerate(report["independent"]):
        arm, group = row["arm"], i // 3
        if not row["submitted"]:
            continue
        trial = cases[group][arm]
        j, = [n for n, step in enumerate(trial["steps"]) if step["selection"]["plan"] == 2
              and not step["selection"]["synthetic"]]
        def submitted(rows):
            return rows[group][arm]
        reject(f"{i} wrong offer", lambda rows: submitted(rows)["steps"][j]["selection"].update(index=0))
        reject(f"{i} extra attempt", lambda rows: submitted(rows)["steps"].insert(j, trial["steps"][j]))
        if row["farm"] is not None:
            reject(f"{i} missing work", lambda rows: submitted(rows).update(work=None))
            reject(f"{i} free improvement", lambda rows: submitted(rows)["work"]["after"].update(
                charges=trial["work"]["before"]["charges"]))
        if row["debit"]:
            reject(f"{i} missing debit", lambda rows: submitted(rows)["payments"][j].update(debit=0))
        if row["moved"] is not None:
            reject(f"{i} different actor", lambda rows: submitted(rows)["steps"][j]["action"].update(unit=2))
        if row["scout_queued"]:
            reject(f"{i} unchanged queue", lambda rows: submitted(rows)["proofs"][j]["effect"].update(after=None))

    reject("missing opening", lambda rows: rows.pop(), city=True)
    reject("committed founding", lambda rows: rows[0]["evidence"].update(commits=1, rollbacks=0), city=True)
    reject("incorrect public yield", lambda rows: rows[0]["evidence"]["panels"]["baseline"]["public"]
           ["total"].update(production=-1), city=True)
    matched = [i for i, row in enumerate(report["founding"]["rows"]) if row["seed"] == 100139 and row["matched"]]
    for i in matched:
        other, = [j for j, r in enumerate(report["founding"]["rows"]) if r["seed"] == 100139 and j != i]
        reject(f"{i} exchanged city panels", lambda rows: rows[i]["evidence"].update(
            panels=rows[other]["evidence"]["panels"]), city=True)
        changed = deepcopy(panels)
        changed[i]["evidence"]["path"][0]["at_three"][1]["visible"] = "0" * 64
        altered = founding.verify(encode(founding, changed))
        require(not altered["rows"][i]["matched"] and not altered["rows"][i]["forecast"]
                and len(altered["rows"]) == 4, "history difference lost or credited")
    print(f"Rejected {len(failed)} inconsistent excerpts. All retry changes were checked by both readers.")


if __name__ == "__main__":
    check()
