"""Reproduce the post-refusal continuation comparison from tracked records or the local signed run."""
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
from scripts.av2 import accord, baseline, causes as c, choice, continuation, custody, earned
from scripts.av2.causes import require, same

BASE = "8f8ee12feb03dd4d4e4caf32eaca22b2b4ab7cc7"
RELEASE = "bbeb277c457abbbcf3ba9f4e99d0386a4af10a4b"
CHECKS = "3752ccd8aba1fd35b9db6ee78ef3f899ecfb6729dc97b62d8d1805d9b84921a7"
GUARD = "15c9f64750ac027ca2e13d775c97669682d1f28e4c408a3fe97e7c4c63760220"
PATCH = "ef38af5b14c80bb32f45837b7fc8579c54c2d0df9cbe3d7120cae9d8d8270bc6"
PROTOCOL = "81fce4795437169758b9515490caddfda61aa89dab3ac0eab9f5e279383a4b77"
RECEIPTS = "8e630de1fd345e0df281d5a1febccc90fc1ad1514ab8386c4e3f926bc834def4"
INVENTORY = "3e6c4e79c6fc2d94638df17e6bdccb2965188c9c3ea1ddffae65ca2eed747090"
PREVIOUS = runpy.run_path(str(HERE.parent / "deployment-268b9ce" / "verify.py"))
OLD = PREVIOUS["OLD"]
render = runpy.run_path(str(HERE / "tables.py"))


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
    require(same(py, done["python"]) and same(rs, done["rust"]) and len(rs) == 11 and len(py) == 41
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


READER = "bf472d7b2d32cdd36e985cd0621803429404d9ed"
READER_PATCH = "345d69e2808159f6d1c03ac5a7251918aa67d977d8c551f0edfea299974404f1"


MEASUREMENT = "f0a1b0fd8110ff3ff5db27566150ce63f5e1da21"
MEASUREMENT_PATCH = "5f97d3d34c2488e317e6b1497712eddf9855f8b242cbfb97a8e9a690fa6e2175"


def tables(comparison, paired):
    result = render["tables"](comparison, paired)
    result["refusals.csv"] = render["refusals"](continuation.controls())
    return result


def matched(text):
    """Align the exact submitted control with each new turn."""
    pairs = []
    check = runpy.run_path(str(HERE.parent / "accord-7cca004" / "repeats.py"))["check"]
    for line, old in zip(text.splitlines(), continuation.controls(), strict=True):
        row = c.decode(line[len(continuation.TAG):])
        for branch, control in zip(row["branches"], old["branches"], strict=True):
            if not branch["trials"]:
                continue
            decision, = control["decisions"]
            for left, right in zip(decision["trials"][6:8], branch["trials"], strict=True):
                check(left)
                check(right)
                pairs.append((left, right))
    return pairs


def public(text):
    require(c.sha(HERE / "protocol.md") == PROTOCOL, "changed protocol")
    require(sha256(text.encode()).hexdigest() == RECEIPTS, "changed public observations")
    comparison = continuation.verify(text)
    dates = runpy.run_path(str(HERE / "timing.py"))["compare"](comparison["proposals"])
    # The original controls, raw trial measurements and observed actions
    # supply a second check on the comparison, independent of status labels.
    direct = runpy.run_path(str(HERE / "measure.py"))["measure"](matched(text))
    for result, trial in zip(direct, comparison["trials"], strict=True):
        score = trial["comparison"]
        require(same([result["turn"], result["variant"]], [trial["turn"], trial["variant"]])
                and all(same(result[k], score[k]) for k in ("available", "scout_queued", "arrived"))
                and (not score["available"] or score["birth"] == result["paid"]),
                "disagreement on actual submitted orders")
    return dict(base=BASE, pin=custody.PIN, protocol_sha256=PROTOCOL, scope="engineering", promotion="HOLD",
                receipts_sha256=RECEIPTS, comparison=comparison, timing=dates, direct=direct)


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
    offline = PREVIOUS["CLOCK"]["offline"](root, "all-python", RELEASE, 3, 46)
    require(earned.extract(log).encode() == gzip.decompress(accord.PARENT.read_bytes()),
            "changed passive choices and earned purchases")
    require(accord.extract(log).encode() == gzip.decompress(continuation.CONTROLS.read_bytes()),
            "changed matched public offer controls")
    reader_tests = PREVIOUS["CLOCK"]["offline"](root, "reader-all", READER, 1, 46)
    require((root / "reader").read_text().strip() == READER and c.sha(root / "reader.patch") == READER_PATCH,
            "changed reader revision")
    require((root / "measurement").read_text().strip() == MEASUREMENT
            and c.sha(root / "measurement.patch") == MEASUREMENT_PATCH, "changed measurement revision")
    text = continuation.extract(log)
    return dict(public(text), signed=signed, controls=controls, offline_python=offline,
                measurement=MEASUREMENT, measurement_patch_sha256=MEASUREMENT_PATCH,
                source_patch_sha256=PATCH, reader=READER, reader_patch_sha256=READER_PATCH,
                reader_tests=reader_tests), text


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
        for name in ("protocol.md", "report.json", "receipts.txt.gz", "tables.py", "measure.py",
                     "timing.py", "test_timing.py", "check.py", *tables(expected["comparison"], matched(text))):
            require(c.sha(root / name) == c.sha(HERE / name), f"publication differs from archive {name}")
        observed, excerpt = evaluate(root, archive)
        require(same(observed, expected) and excerpt == text, "different full report")
    for name, value in tables(observed["comparison"], matched(text)).items():
        require(value.encode() == (HERE / name).read_bytes(), f"different {name}")
    print(json.dumps(dict(forecast=observed["comparison"]["forecast"], public=observed["timing"]["public"],
                          first_seen=observed["timing"]["first_seen"], promotion=observed["promotion"],
                          verified_archive=archive is not None), indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
