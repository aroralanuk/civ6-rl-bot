"""Reproduce the matched purchase comparison from tracked records or the local signed run."""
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
from scripts.av2 import accord, baseline, causes as c, choice, continuation, custody, earned, purchase_recheck, step_audit
from scripts.av2.causes import require, same

BASE = "88fdd96a1bbb18ae8f8f2a6b3292a0830a1b8631"
RELEASE = "4b9fd48774ce968b9e61894794fd607d78512013"
CHECKS = "bd4f12ae477567c49ec754fb504c5d4a0f867a627db61fa620f52c071bda544c"
GUARD = "b88f22fee544efa9189978105067de5163f10252c4580260954ac84adbc48e81"
PATCH = "b88783c0683f6ca5cb437ecab265bf45280daa97603e192807c3ab45eef6b734"
PROTOCOL = "9a9578f4f0db97a056ce1c5a4e2941575102e7529b6f756d70dd8dee41a2e432"
RECEIPTS = "46f898528d3526b50dd0c58960d92ab5a5ae38d5dbe9013680d6edde71fb7525"
INVENTORY = "3069f2429a128ccac9dc4e6701ea30952a3b03824533bdc41ef36056765db798"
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
    require(same(py, done["python"]) and same(rs, done["rust"]) and len(rs) == 11 and len(py) == 45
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
    require(sha256(text.encode()).hexdigest() == RECEIPTS, "changed public purchase excerpt")
    comparison = purchase_recheck.verify(text)
    measured = runpy.run_path(str(HERE / "recount.py"))["recount"](text)
    require(len(measured) == 36 and same(comparison["rows"], measured),
            "independent payment comparison differs")
    return dict(scope="engineering", promotion="HOLD", pin=custody.PIN, base=BASE, protocol_sha256=PROTOCOL,
                receipts_sha256=RECEIPTS, comparison=comparison, independent=measured,
                retrospective=runpy.run_path(str(HERE / "boundaries.py"))["audit"](continuation.controls()))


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
    offline = PREVIOUS["CLOCK"]["offline"](root, "all-python", RELEASE, 3, 50)
    require(earned.extract(log).encode() == gzip.decompress(accord.PARENT.read_bytes()),
            "changed passive choices and earned purchases")
    require(accord.extract(log).encode() == gzip.decompress(continuation.CONTROLS.read_bytes()),
            "changed matched public offer controls")
    require(continuation.extract(log).encode() == gzip.decompress(step_audit.PRIOR.read_bytes()),
            "changed earlier post-refusal continuations")
    steps = gzip.decompress((HERE.parent / "step-c6d2908" / "receipts.txt.gz").read_bytes())
    require(sha256(steps).hexdigest() == "81a6d18eab44ebd16ee097be9a6be148cef552e5f973e3dd5483b7eba6272aa1"
            and step_audit.extract(log).encode() == steps, "changed public movement checks")
    text = purchase_recheck.extract(log)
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
        template = Path(__file__).read_text().replace(f'INVENTORY = "{INVENTORY}"', 'INVENTORY = "PENDING"')
        require(template == (root / "verify.template").read_text(), "different verification code")
        for name in ("protocol.md", "report.json", "receipts.txt.gz", "tables.py",
                     "boundaries.py", "test_boundaries.py", "recount.py", "test_recount.py", "check.py", *tables(expected["comparison"], text)):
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
