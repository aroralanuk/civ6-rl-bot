"""Reproduce the public step and two-birth comparison from tracked records or the local signed run."""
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
from scripts.av2 import accord, baseline, causes as c, choice, continuation, custody, earned, step_audit
from scripts.av2.causes import require, same

BASE = "c6d2908fcfd0029be84801a40028e97bc96977fc"
RELEASE = "a0d2a4ecb47082cdac7e484a1e81126e33ec4312"
READER = "f13f2967e26541453fa63a08aebfb90833f308b5"
READER_PATCH = "93a3ee3ba368eed0a02a95ee2e5509e012c3363b8f04db91b3798d1d6c269f68"
CHECKS = "f1629f037faa12dc438aaae2fb724b3b0a23a38ee40088e704298881ebd61828"
GUARD = "32c0eb9377ba0715e8e1da627e0229542d405f5439de8c130658edb9e9e00911"
PATCH = "5cbc80807995a4d03ca1d3e568579da85235fe2dc5e6250e42dbe46efb1e5a58"
PROTOCOL = "fba2bcab89cce587f76753e2a5cc35b3fb5098ba8c780767e0e70148cbdfa926"
RECEIPTS = "81a6d18eab44ebd16ee097be9a6be148cef552e5f973e3dd5483b7eba6272aa1"
INVENTORY = "1fcf40b31b0c8c79d2db6b161c7a45681c589d7b3306aaf14e30a8ea8922433a"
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
    require(same(py, done["python"]) and same(rs, done["rust"]) and len(rs) == 11 and len(py) == 43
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
    require(sha256(text.encode()).hexdigest() == RECEIPTS, "changed public step excerpt")
    comparison = step_audit.verify(text)
    measured = runpy.run_path(str(HERE / "recount.py"))["recount"](text)
    fields = "seed seat branch turn variant paid free arrived scout_queued applied first_failure missing lost_sight".split()
    for row, independent in zip(comparison["assignments"], measured, strict=True):
        require(same([row[k] for k in fields], [independent[k] for k in fields]),
                "independent observation differs from the turn comparison")
    return dict(scope="engineering", promotion="HOLD", pin=custody.PIN, base=BASE, protocol_sha256=PROTOCOL,
                receipts_sha256=RECEIPTS, comparison=comparison, independent=measured)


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
    offline = PREVIOUS["CLOCK"]["offline"](root, "all-python", RELEASE, 3, 48)
    require(earned.extract(log).encode() == gzip.decompress(accord.PARENT.read_bytes()),
            "changed passive choices and earned purchases")
    require(accord.extract(log).encode() == gzip.decompress(continuation.CONTROLS.read_bytes()),
            "changed matched public offer controls")
    require(continuation.extract(log).encode() == gzip.decompress(step_audit.PRIOR.read_bytes()),
            "changed earlier post-refusal continuations")
    reader_tests = PREVIOUS["CLOCK"]["offline"](root, "reader-all", READER, 1, 48)
    require((root / "reader").read_text().strip() == READER and c.sha(root / "reader.patch") == READER_PATCH,
            "changed reporting revision")
    text = step_audit.extract(log)
    return dict(public(text), signed=signed, controls=controls, offline_python=offline,
                reader=READER, reader_patch_sha256=READER_PATCH, reader_tests=reader_tests,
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
        template = Path(__file__).read_text().replace(f'INVENTORY = "{INVENTORY}"', 'INVENTORY = "PENDING"')
        require(template == (root / "verify.template").read_text(), "different verification code")
        for name in ("protocol.md", "report.json", "receipts.txt.gz", "tables.py",
                     "recount.py", "test_recount.py", "check.py", *tables(expected["comparison"], text)):
            require(c.sha(root / name) == c.sha(HERE / name), f"publication differs from archive {name}")
        observed, excerpt = evaluate(root, archive)
        require(same(observed, expected) and excerpt == text, "different full report")
    for name, value in tables(observed["comparison"], text).items():
        require(value.encode() == (HERE / name).read_bytes(), f"different {name}")
    summary = observed["comparison"]
    print(json.dumps(dict(forecast=summary["forecast"], trials=len(summary["assignments"]),
                          promotion=observed["promotion"], verified_archive=archive is not None),
                     indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
