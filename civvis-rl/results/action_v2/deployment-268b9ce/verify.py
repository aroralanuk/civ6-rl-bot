"""Recompute the local deployment observations. An archive also verifies the signed run."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from scripts.av2 import (baseline, causes as c, custody, deployment, diagnosis_controls,
                         engineering_pairs, refresh_controls)
from scripts.av2.causes import require, same

BASE = "268b9ce0dced1e3b446b082e17deaff499b580ef"
RELEASE = "6873b731ae975d05c1f1829a7b7172d0530270d5"
READER = "8a46684591b05c931920c15663a465c4eb56c503"
PROTOCOL = "acd4670ff81665547da820d878107be2ec283675326019dcd08b8a79ea9cf232"
CHECKS = "e04413450408138988c889d5454c305b6391ee018ed2d7f59cd3a09350095cd8"
GUARD = "2541a74f23f2021e060893661b9273e61a34e10b6f64713ed0f439d9c81a48e8"
INVENTORY = "49fe2313795c88b11664f45fe13d8e2555a9e500e8e9dfc802308f76112cbe8c"
CLOCK = runpy.run_path(str(HERE.parent / "clock-21af7d12f832" / "verify.py"))
OLD = CLOCK["PREVIOUS"]


def regression(root, archive):
    folder = root / "signed-01"
    body = (folder / "fast.json").read_bytes()
    subprocess.run(["ssh-keygen", "-Y", "verify", "-I", "coordinator", "-n", "av2.fast",
                    "-f", folder / "allowed_signers", "-s", folder / "fast.json.sig"],
                   input=body, check=True, stdout=subprocess.DEVNULL)
    require(same(c.decode(body), dict(schema="av2.fast/1", accepted=list(range(20, 27)), task=29)),
            "wrong engineering selection")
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
    require(same(py, done["python"]) and same(rs, done["rust"]) and len(rs) == 11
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


def history(log, archive):
    """Reuse the six already authenticated N controls. Do not book them a second time."""
    prior = archive / CLOCK["INVENTORY"]
    OLD["inventory"](prior, CLOCK["INVENTORY"])
    previous = (prior / "signed-01/checks.log").read_text()
    for pattern, count in ((r"av2_trace (?:matched|index|start|visible) [^\n]+", 52),
                           (r"^av2_(?:opening|narrow) case .+$", 8), (r"^av2_buy_rows .+$", 6)):
        rows = re.findall(pattern, log, re.M)
        require(len(rows) == count and rows == re.findall(pattern, previous, re.M),
                "historical trace, opening or purchase encoding changed")
    _, menu, replay = CLOCK["pairs"](log)
    _, old_menu, old_replay = CLOCK["pairs"](previous)
    require(same(OLD["stable"]([menu, replay]), OLD["stable"]([old_menu, old_replay])),
            "changed clocked engineering histories")
    controls = CLOCK["controls"](prior)
    audit = engineering_pairs.verify(menu, replay, controls, clocked=True)
    paired = c.read(prior / "report.json")["paired"]
    require(same(audit, paired["comparison"]), "changed independent native comparisons")
    for group, records in (("controls", controls), ("menu", menu), ("replay", replay)):
        require(same(CLOCK["project"](group, records), paired["groups"][group]), "changed " + group)
    return dict(archive=CLOCK["INVENTORY"], historical_controls=len(controls),
                menu_pairs=len(menu), replay_pairs=len(replay), opening_records=8, purchase_labels=6,
                events=paired["events"], clocks=paired["clocks"], replay_selections=paired["selection_records"])


def extract(log):
    return "".join(line + "\n" for line in deployment._stream(log))


def public(text):
    require(c.sha(HERE / "protocol.md") == PROTOCOL, "changed pre-run protocol")
    require(text == extract(text), "unexpected material in the deployment excerpt")
    checks = runpy.run_path(str(HERE / "checks.py"))["challenge"](text)
    return dict(scope="engineering", promotion="HOLD", pin=custody.PIN, base=BASE, protocol_sha256=PROTOCOL,
                receipts_sha256=hashlib.sha256(text.encode()).hexdigest(), deployment=deployment.verify(text),
                evidence_checks=checks, historical=diagnosis_controls.verify(), continuations=refresh_controls.verify())


def evaluate(root, archive):
    require((root / "revision").read_text().strip() == RELEASE and (root / "base").read_text().strip() == BASE
            and (root / "pin").read_text().strip() == custody.PIN
            and (root / "reader-revision").read_text().strip() == READER
            and c.sha(root / "protocol.md") == PROTOCOL, "different inputs")
    red = (root / "chain-red.log").read_text()
    require(red.count("Failed: DID NOT RAISE ValueError") == 6 and red.count("\nFAILED ") == 6
            and "Passed all 4 AV2 fixture modules" in (root / "chain-green.log").read_text(),
            "different failed-deployment regression checks")
    require("Reproduced the 36-case report and rejected 108 incomplete turn reports."
            in (root / "history-check.log").read_text(), "missing historical report check")
    regression_result, log = regression(root, archive)
    text = extract(log)
    payload = public(text)
    require(same(payload["deployment"], deployment.verify(log)), "excerpt changed the result")
    require(c.sha(HERE / "checks.py") == c.sha(root / "challenges.py")
            and same(payload["evidence_checks"], c.read(root / "challenges.json")),
            "offline checker results changed")
    reader = dict(revision=READER, source_patch_sha256=c.sha(root / "reader.patch"), new_rejections=6,
                  offline_python=CLOCK["offline"](root, "reader-all", READER, 1, 39))
    return dict(payload, signed=regression_result, controls=history(log, archive), reader=reader,
                offline_python=CLOCK["offline"](root, "all-python", RELEASE, 4, 39),
                source_patch_sha256=c.sha(root / "source.patch")), text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", nargs="?", type=Path, help="Local action_v2 archive parent")
    archive = parser.parse_args().archive
    expected = c.read(HERE / "report.json")
    text = (HERE / "receipts.txt").read_bytes().decode()
    if archive is None:
        observed = public(text)
        require(same(observed, {key: expected[key] for key in observed}), "public observations changed")
    else:
        root = archive / INVENTORY
        OLD["inventory"](root, INVENTORY)
        observed, excerpt = evaluate(root, archive)
        require(same(observed, expected) and excerpt == text
                and c.sha(root / "report.json") == c.sha(HERE / "report.json"), "published report differs")
    print(json.dumps(observed, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
