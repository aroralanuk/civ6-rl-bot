"""Exercise the reader on altered in-memory copies of the published records."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy


HERE = Path(__file__).resolve().parent
reader = runpy.run_path(str(HERE / "verify.py"))
accord = reader["accord"]
audit = runpy.run_path(str(HERE / "score.py"))["audit"]


def main():
    raw = gzip.decompress((HERE / "receipts.txt.gz").read_bytes())
    if sha256(raw).hexdigest() != reader["RECEIPTS"]:
        raise ValueError("unexpected input")
    rows = [json.loads(line.removeprefix(accord.TAG)) for line in raw.decode().splitlines()]

    def score():
        text = "".join(accord.TAG + json.dumps(r, separators=(",", ":"), allow_nan=False) + "\n" for r in rows)
        return audit(accord.verify(text), text)

    if score() != reader["public"](raw.decode())["comparison"]:
        raise ValueError("copies disagree before changes")
    failures = {}

    def changed(name, obj, key, value):
        old = obj[key]
        if old == value:
            raise ValueError("no change for " + name)
        obj[key] = value
        try:
            score()
        except ValueError as exc:
            failures[name] = str(exc)
        else:
            raise ValueError("accepted inconsistent " + name)
        finally:
            obj[key] = old

    # Grid, control and offer checks are independent of the outcomes.
    cases = [d for r in rows for b in r["branches"] for d in b["decisions"]]
    changed("missing decision", rows[0]["branches"][0], "decisions", [])
    changed("changed decision turn", cases[0], "turn", 0)
    changed("missing setting", cases[0], "trials", cases[0]["trials"][:-1])
    trials = [t for d in cases for t in d["trials"]]
    changed("wrong mask", trials[0], "mask", 2)
    changed("prior control", trials[0]["steps"][0], "menu", [])
    changed("out-of-range index", trials[3]["steps"][2]["selection"], "index", 512)

    def probe(name, obj, field, value):
        if name not in failures:
            changed(name, obj, field, value)

    for trial in trials:
        report = trial["report"]
        # Keep the aggregate count consistent while relabelling one blocked retry.
        for entry in report["ledger"]:
            if (entry["status"] == "prevented" and entry["action"]["type"] == "propose_deal"
                    and "unoffered instead of prevented" not in failures):
                report["prevented"] -= 1
                try:
                    changed("unoffered instead of prevented", entry, "status", "unoffered")
                finally:
                    report["prevented"] += 1
        for step, proof, payment in zip(trial["steps"], trial["proofs"], trial["payments"], strict=True):
            if len(step["menu"]) > proof["base"]:
                probe("lost additions", proof, "eligible", [])
            if payment and not step["refused"]:
                probe("missing payment", payment, "debit", 0)
                if payment["birth"] is not None:
                    probe("wrong paid actor", payment, "birth", payment["birth"] + 1)
                if payment["plot"]:
                    probe("missing plot transfer", payment["plot"], "owned_tiles", [False, False])
            effect = proof["effect"]
            if not effect:
                continue
            kind = effect["kind"]
            if step["refused"]:
                probe("missing refusal", proof, "error", None)
                if kind == "propose_deal":
                    probe("pending deal on refusal", effect["after"], "next_deal_id",
                          effect["before"]["next_deal_id"] + 1)
            elif kind == "propose_deal":
                probe("instant settlement", effect["after"], "at_war", False)
                probe("wrong expiry", effect["added"], "expires", effect["added"]["expires"] + 1)
                probe("wrong parties", effect["added"], "to", effect["added"]["from"])
            elif kind == "choose_dedication":
                probe("unspent dedication", effect, "after", effect["before"])
            elif kind == "choose_pantheon":
                probe("wrong belief cost", effect, "cost", 0)
                if effect["free_births"]:
                    probe("omitted free unit", effect, "free_births", [])
            elif kind == "produce":
                probe("missing production front", effect, "after", None)
    if len(failures) != 20:
        raise ValueError(f"exercised only {len(failures)} of the 20 expected changes")
    print(json.dumps(failures, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
