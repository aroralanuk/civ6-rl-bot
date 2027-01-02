"""Reproduce the matched public offer comparison from tracked records or the local signed run."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from scripts.av2 import accord, baseline, causes as c, choice, custody, earned
from scripts.av2.causes import require, same

BASE = "7cca0045743da83df8bf8248917506bdd4f0cfb9"
RELEASE = "2b71d00de1c203e0150c51cfcacf6ffd7fd422c3"
CHECKS = "1d987ae43d747b01c6538bc2371d019dc43c8ff24f2c16943b5162cf74d09961"
GUARD = "0ecd190dd1089d4177cc250258ffb32a878367f76c64a78960712837ce3e345c"
PATCH = "a28263a4eefbb09783d0282d41e799616f37c157663490dad10d7112b26aed9e"
PROTOCOL = "97de1a0e8d9768fcf1bf0702490b368fdb948a908058a619ff8e54956bfda821"
RECEIPTS = "761d5c55018696375577f27e53e88e874c362f2e4a977d5194590ac29aff535c"
INVENTORY = "a40980b7491fa65c8a6339e615d1c4b978d5e4729a608a7d7ff6603bc19c62c0"
PREVIOUS = runpy.run_path(str(HERE.parent / "deployment-268b9ce" / "verify.py"))
OLD = PREVIOUS["OLD"]
tables = runpy.run_path(str(HERE / "tables.py"))["tables"]


def regression(root, archive):
    folder = root / "signed-01"
    body = (folder / "fast.json").read_bytes()
    subprocess.run(["ssh-keygen", "-Y", "verify", "-I", "coordinator", "-n", "av2.fast",
                    "-f", folder / "allowed_signers", "-s", folder / "fast.json.sig"],
                   input=body, check=True, stdout=subprocess.DEVNULL)
    require(same(c.decode(body), dict(schema="av2.fast/1", accepted=list(range(20, 27)), task=29)),
            "changed engineering task list")
    plan, seen, done, results = (c.read(folder / (k + ".json"))
                                 for k in ("schedule", "observed", "verified", "results"))
    baseline.check_source(plan["source"], RELEASE)
    require(done["head"] == RELEASE and plan["id"] == "engineering/fast29/" + RELEASE
            and plan["split"] == OLD["ENGINEERING_SPLIT"] and c.sha(root / "signed.py") == plan["guard"] == GUARD
            and plan["workers"] == 3 and plan["test_threads"] == 1
            and plan["pending"] == results["pending"] == [27, 28, *range(30, 50)]
            and done["promotion"] == "HOLD" and seen["exit"] == 0, "unauthenticated run")
    require(c.sha(folder / "checks.log") == seen["checks_sha256"]
            and c.sha(folder / "results.json") == seen["results_sha256"]
            and c.digest(plan["checks"]) == CHECKS
            and same(plan["checks"], [[row["task"], row["command"]] for row in results["checks"]])
            and all(row["passed"] is True for row in results["checks"]), "incomplete signed targets")
    log = (folder / "checks.log").read_text()
    py = list(map(int, re.findall(r"^(\d+) passed(?:, [^\n]+)? in [\d.]+s$", log, re.M)))
    rs = list(map(int, re.findall(r"^test result: ok\. (\d+) passed; 0 failed; 0 ignored; 0 measured; "
                                  r"0 filtered out;", log, re.M)))
    require(same(py, done["python"]) and same(rs, done["rust"]) and len(rs) == 11 and len(py) == 38
            and len(py) + len(rs) == done["targets"] == len(plan["checks"])
            and sum(py) + sum(rs) == done["tests"], "inconsistent test totals")
    starts = re.findall(r"av2_[\w.-]+ start [^\n]+", log)
    require(starts == OLD["physical"](archive) == plan["starts"] == seen["starts"]
            and len(starts) == done["starts"] == 188, "different physical start schedule")
    seeds = [int(s.split()[2]) for s in starts]
    OLD["reconcile"](folder / "engineering", plan["id"], seeds, "engineering", done["ledger_sha256"])
    return dict(revision=RELEASE, checks_sha256=seen["checks_sha256"], ledger_sha256=done["ledger_sha256"],
                targets=done["targets"], python=sum(py), rust=sum(rs), tests=done["tests"],
                seconds=results["seconds"], starts=len(starts), by_seed=dict(Counter(map(str, seeds)))), log


def public(text):
    require(c.sha(HERE / "protocol.md") == PROTOCOL, "changed protocol")
    require(sha256(text.encode()).hexdigest() == RECEIPTS, "changed accord observations")
    audit = runpy.run_path(str(HERE / "score.py"))["audit"]
    comparison = audit(accord.verify(text), text)
    return dict(base=BASE, pin=custody.PIN, protocol_sha256=PROTOCOL, scope="engineering", promotion="HOLD",
                receipts_sha256=RECEIPTS, comparison=comparison)


def evaluate(root, archive):
    for name, value in [("revision", RELEASE), ("base", BASE), ("pin", custody.PIN)]:
        require((root / name).read_text().strip() == value, f"wrong {name}")
    require(c.sha(root / "protocol.md") == PROTOCOL and c.sha(root / "source.patch") == PATCH,
            "changed input or source patch")
    signed, log = regression(root, archive)
    require(PREVIOUS["extract"](log).encode() == choice.PARENT.read_bytes(), "changed scripted controls")
    require(choice.extract(log).encode() == gzip.decompress(earned.HISTORICAL.read_bytes()),
            "changed teacher choices")
    controls = PREVIOUS["history"](log, archive)
    offline = PREVIOUS["CLOCK"]["offline"](root, "all-python", RELEASE, 2, 43)
    require(earned.extract(log).encode() == gzip.decompress(accord.PARENT.read_bytes()),
            "changed passive choices and earned purchases")
    text = accord.extract(log)
    return dict(public(text), signed=signed, controls=controls, offline_python=offline,
                source_patch_sha256=PATCH), text


def tally(turns):
    """Score each cell from the checked requests, independent of the raw-record recount."""
    result = Counter(runs=len(turns), indexed=0, refused=0, peace_submitted=0, peace_pending=0,
                     dedications=0, pantheons=0, free_births=0, paid=0, paid_moves=0,
                     paid_goals=0, moved_units=0)
    for turn in turns:
        result.update(indexed=turn["indexed"], refused=turn["refusals"], paid=turn["paid"])
        born = {}
        for entry in turn["purchases"]:
            if entry["refused"]:
                continue
            a = entry["order"]
            item = {"buy": "unit", "buy_building": "building", "buy_district": "district"}.get(a["type"])
            kind = a[item] if item else "plot"
            result["paid_" + kind] += 1
            if item == "unit":
                born[entry["payment"]["birth"]] = kind
        for entry in turn["effects"]:
            kind, ok = entry["action"]["type"], entry["error"] is None
            if kind == "propose_deal":
                result["peace_submitted"] += 1
                result["peace_pending"] += ok
            if kind == "choose_dedication":
                result["dedications"] += ok
            if kind == "choose_pantheon":
                result["pantheons"] += ok
                for u in entry["effect"]["free_births"]:
                    result["free_births"] += 1
                    result["free_" + u["kind"]] += 1
        result["moved_units"] += len({m["actor"] for m in turn["paid_moves"]})
        for move in turn["paid_moves"]:
            result["paid_moves"] += 1
            result["moves_" + born[move["actor"]]] += 1
            result["paid_goals"] += move["arrived"]
    return dict(result)


def reconcile(comparison, recount):
    cells = {f"{m}_{v}": tally([t for t in comparison["trials"] if (t["mask"], t["variant"]) == (m, v)])
             for m, v in accord.SETTINGS}
    require(same(cells, recount["cells"]) and same(tally(comparison["trials"]), recount["totals"]),
            "per-setting recount differs")
    originals = [r for r in recount["settlers"] if r["mask"] < 4]
    for score, direct in zip(comparison["primary"], originals, strict=True):
        require(all(same(score[k], direct[k]) for k in ("branch", "mask", "variant"))
                and same(score["birth"], direct["id"]) and same(score["moved_steps"], direct["moves"]),
                "different original Settler or displacement")
        # The direct receipt tracks final position. A requested arrival is
        # independently checked against the movement destination in score.py.
        if score["arrived"] and direct["moves"] == 1:
            require(direct["arrived"], "one-step Settler destination differs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", nargs="?", type=Path, help="Local action_v2 archive parent")
    archive = parser.parse_args().archive
    expected = c.read(HERE / "report.json")
    text = gzip.decompress((HERE / "receipts.txt.gz").read_bytes()).decode()
    if archive is None:
        observed = public(text)
        require(same(observed, {key: expected[key] for key in observed}), "public observations changed")
    else:
        root = archive / INVENTORY
        OLD["inventory"](root, INVENTORY)
        # The archived verifier predates its own inventory digest.
        template = Path(__file__).read_text().replace(f'INVENTORY = "{INVENTORY}"', 'INVENTORY = "PENDING"')
        require(template == (root / "verify.template").read_text(), "different verification code")
        for name in ("protocol.md", "tables.py", "report.json", "receipts.txt.gz",
                     "recount.py", "recount.json", "score.py", "test_score.py", "repeats.py",
                     "test_repeats.py", "check.py", "menus.py", "menus.csv", "test_menus.py",
                     *tables(expected["comparison"])):
            require(c.sha(root / name) == c.sha(HERE / name), f"publication differs from archive {name}")
        observed, excerpt = evaluate(root, archive)
        require(same(observed, expected) and excerpt == text, "different full report")
    windows = runpy.run_path(str(HERE / "menus.py"))["render"](text)
    require(windows.encode() == (HERE / "menus.csv").read_bytes(), "different post-purchase offers")
    for name, value in tables(observed["comparison"]).items():
        require(value.encode() == (HERE / name).read_bytes(), f"different {name}")
    recount = runpy.run_path(str(HERE / "recount.py"))["recount"](observed["receipts_sha256"])
    require(same(recount, c.read(HERE / "recount.json")), "changed direct recount")
    comparison = observed["comparison"]
    reconcile(comparison, recount)
    counts = recount["totals"]
    print(json.dumps(dict(totals=counts, forecast=comparison["forecast"],
                          promotion=observed["promotion"], verified_archive=archive is not None),
                     indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
