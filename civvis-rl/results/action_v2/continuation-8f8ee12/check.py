"""Run read-only consistency checks on copies of the published engineering records."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
reader = runpy.run_path(str(HERE / "verify.py"))
study = reader["continuation"]
measure = runpy.run_path(str(HERE / "measure.py"))["measure"]


def main():
    raw = gzip.decompress((HERE / "receipts.txt.gz").read_bytes())
    if sha256(raw).hexdigest() != reader["RECEIPTS"]:
        raise ValueError("unexpected study observations")
    cases = [json.loads(line.removeprefix(study.TAG)) for line in raw.decode().splitlines()]

    def inspect():
        text = "".join(study.TAG + json.dumps(r, separators=(",", ":"), allow_nan=False) + "\n" for r in cases)
        report = study.verify(text)
        direct = measure(reader["matched"](text))
        return report, direct

    checked = reader["public"](raw.decode())
    if inspect() != (checked["comparison"], checked["direct"]):
        raise ValueError("record copies disagree")
    failures = {}

    def changed(label, obj, key, value):
        old = obj[key]
        if old == value:
            raise ValueError("unchanged field in " + label)
        obj[key] = value
        try:
            inspect()
        except ValueError as exc:
            failures[label] = str(exc)
        else:
            raise ValueError("accepted inconsistent " + label)
        finally:
            obj[key] = old

    blocked, opened = cases[1]["branches"]
    changed("missing blocked control", blocked, "trials", blocked["trials"][1:])
    changed("misassigned budget", opened, "trials", opened["trials"][::-1])
    changed("unselected turn", cases[0]["branches"][1], "trials", opened["trials"])
    changed("wrong seat", cases[1], "seat", 0)
    changed("omitted passive turn", opened, "observations", opened["observations"][:-1])
    changed("detached public digest", opened["observations"][-1], "view", "0" * 64)
    changed("changed minimum", blocked["observations"][0], "minimum", 10)
    changed("terrain observations", cases[3]["branches"][1], "observations", opened["observations"])
    trial = opened["trials"][0]
    changed("wrong offer setting", trial, "mask", 1)
    changed("changed payment", trial["payments"][2], "debit", 0)
    changed("swapped birth", trial["payments"][2], "birth", 27)
    changed("missing refusal", trial["steps"][4], "refused", False)
    changed("false treaty", trial["proofs"][4]["effect"]["after"], "at_war", False)
    changed("wrong rollback", trial["report"], "commits", 1)
    later = blocked["trials"][1]["report"]["ledger"]
    suffix = [e for e in later if e["plan"] == 2 and e["status"] == "cancelled"]
    if suffix:
        changed("changed unused second proposal", suffix[-1], "action", {"type": "fortify", "unit": 4})

    for i, t in enumerate(checked["comparison"]["trials"]):
        target = cases[1]["branches"][i // 2]["trials"][i % 2]
        score = t["comparison"]
        if score["scout_queued"]:
            changed(f"missing production {i}", target["proofs"][score["scout_step"]]["effect"],
                    "after", None)
        if score["arrived"]:
            step = target["steps"][score["move_step"]]
            changed(f"wrong move index {i}", step["selection"], "index", 0)
            changed(f"wrong actor {i}", step["action"], "unit", 4)
            roster = step["after"]["units"]
            paid, = [u for u in roster if u["id"] == score["birth"]]
            changed(f"no displacement {i}", paid, "pos", score["origin"])
    print(json.dumps(failures, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
