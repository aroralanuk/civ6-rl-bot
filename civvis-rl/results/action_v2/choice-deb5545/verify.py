"""Reproduce the one-turn audit from tracked records or the local signed run."""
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
from scripts.av2 import baseline, causes as c, choice, custody
from scripts.av2.causes import require, same

BASE = "deb5545dfa5783127bd81800712e48b5a6f9a0da"
RELEASE = "c19a2d67cdd570276defcf14293153e48a2873ff"
CHECKS = "1c87f05ae2583f8b3a2ffe13d2acb6a300c1596c7277cfa67891857ca0b98f15"
GUARD = "ee14f998e2e3210b1be88455055bc19e844b6608c10f1b9ef730238345e0bc46"
PATCH = "ae1ca249fecf19ce37bf7c975f4cc9e391d45ec763b165e521806f5f56ae5137"
PROTOCOL = "c1ef1e90a39bd6e460e12368c5f46911453bc21ea768931c81bbca71898a8874"
INVENTORY = "5f2d87d4550593f3179e8b9aa0f1ca2b60293b5429ead6078bf8718692162dfe"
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
    require(same(py, done["python"]) and same(rs, done["rust"]) and len(rs) == 11 and len(py) == 37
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
    require(c.sha(HERE / "protocol.md") == PROTOCOL, "changed pre-run protocol")
    return dict(base=BASE, pin=custody.PIN, protocol_sha256=PROTOCOL, scope="engineering", promotion="HOLD",
                receipts_sha256=sha256(text.encode()).hexdigest(), comparison=choice.verify(text))


def evaluate(root, archive):
    for name, value in [("revision", RELEASE), ("base", BASE), ("pin", custody.PIN)]:
        require((root / name).read_text().strip() == value, f"wrong {name}")
    require(c.sha(root / "protocol.md") == PROTOCOL and c.sha(root / "source.patch") == PATCH,
            "changed input or source patch")
    signed, log = regression(root, archive)
    require(PREVIOUS["extract"](log).encode() == choice.PARENT.read_bytes(), "scripted control changed")
    controls = PREVIOUS["history"](log, archive)
    offline = PREVIOUS["CLOCK"]["offline"](root, "all-python", RELEASE, 4, 42)
    text = choice.extract(log)
    return dict(public(text), signed=signed, controls=controls, offline_python=offline,
                source_patch_sha256=PATCH), text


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
        for name in ("protocol.md", "expectations.md", "tables.py", "paths.py", "recount.py", "recount.json",
                     "report.json", "receipts.txt.gz", "turns.csv", "pairs.csv", "treasury.csv"):
            require(c.sha(root / name) == c.sha(HERE / name), f"published file differs from archive {name}")
        observed, excerpt = evaluate(root, archive)
        require(same(observed, expected) and excerpt == text, "published report differs")
    for name, value in tables(text, observed["comparison"]).items():
        require(value.encode() == (HERE / name).read_bytes(), f"different {name}")
    check = runpy.run_path(str(HERE / "recount.py"))
    require(observed["receipts_sha256"] == check["NEW"], "wrong experiment")
    recounted = check["recount"](check["cases"](text.encode(), b"av2_choice case "))
    require((json.dumps(recounted, indent=2, sort_keys=True) + "\n").encode() == (HERE / "recount.json").read_bytes(),
            "different decision recount")
    print(json.dumps(observed, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
