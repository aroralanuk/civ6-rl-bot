"""Reproduce the repeated-offer and founding comparisons from tracked records or the local signed run."""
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
from scripts.av2 import accord, baseline, causes as c, choice, continuation, custody, earned, founding, purchase_recheck, retry, step_audit
from scripts.av2.causes import require, same

BASE = "da0c0c92e45661a8ef08cf7e9e69b2285065f4ff"
RELEASE = "7a6eafc78a3acf7fff9e67989655daf8be920b4a"
CHECKS = "b4a7d983a1957ec3869b300950cdde7c8d839b7dbf8b2b2c1b334b4d877a7a18"
GUARD = "7dd1d99dfb637d6cdb75d9954d66bd051b24a4e3f9bd8384e092a728862f7edf"
PATCH = "4750c2703ce31d55a128e536dd979e7d7533aa2d1f0f36f4b3de7e645396d14f"
PROTOCOL = "7f13e193e6c7e5495cd9f9ab62b9469333c92a57dbd38c69b927160603e70b14"
RECEIPTS = "ed6f39606d91721bcbec6e374dc05b9ac17d4423cf243086d53893383568416b"
FOUNDING = "2ba0619fb1ef66f1bb32d2eb98a1ecc268ade7c06e95fa30a22a0638fee96b7e"
INVENTORY = "726ef3d9be72d644ed99998d7055b7e96a08b1cbdd3293422d01b5dcc6605d1f"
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
    require(same(py, done["python"]) and same(rs, done["rust"]) and len(rs) == 11 and len(py) == 48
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


def review():
    """Keep the closed run's own status separate from the subsequent decision."""
    diagnostic = runpy.run_path(str(HERE / "development.py"))["verify"]()
    require(diagnostic["run_sha256"] == "078e38dd0d4b7e6f75cf9895aefc80d150e035016bff340d072428ddcb152092"
            and diagnostic["matrix_sha256"] == "112f09edb77bfb6660c0ddb41e3f40dca8e65f78efbe93cb1266f1c13ca087e7"
            and diagnostic["chains_sha256"] == "a8c9ede75c37307684eab70df3f8d613c2e2b020bb6ace6a24e7b99c9d3aab31"
            and diagnostic["upstream_clearance"] == "unverified"
            and diagnostic["acceptance"] == diagnostic["promotion"] == diagnostic["confirmation"] == "HOLD"
            and diagnostic["strategic_causality"] == "unproven", "unexpected development inputs")
    return dict(schema="av2.development-disposition/1", reviewed_at=BASE,
                decision="accepted for closed Task 27 development diagnosis only",
                upstream="Tasks 24–26 reconciled for this run", timing="excluded",
                screening="HOLD", confirmation="HOLD", promotion="HOLD",
                archive="25df87924de83b9742dac72d8c97734b50a4f3dd763b27803e89e6a319e4a249",
                published_evidence=diagnostic)


def public(text, cities):
    require(c.sha(HERE / "protocol.md") == PROTOCOL, "changed protocol")
    require(sha256(text.encode()).hexdigest() == RECEIPTS
            and sha256(cities.encode()).hexdigest() == FOUNDING, "changed engineering excerpt")
    comparison = retry.verify(text)
    measured = runpy.run_path(str(HERE / "recount.py"))["recount"](text)
    require(len(measured) == 18 and same(comparison["rows"], measured), "independent recount differs")
    diagnostics = runpy.run_path(str(HERE / "adjacent.py"))
    cross_check = diagnostics["compare"](retry, text)
    comparison["tails"] = diagnostics["tails"](retry, text, measured)
    panels = founding.verify(cities)
    panels["paths"] = runpy.run_path(str(HERE / "paths.py"))["report"](founding, cities, panels["rows"])
    return dict(scope="engineering", cross_check=cross_check, promotion="HOLD", pin=custody.PIN, base=BASE,
                protocol_sha256=PROTOCOL, receipts_sha256=RECEIPTS, founding_sha256=FOUNDING,
                comparison=comparison, independent=measured, founding=panels,
                development=review())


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
    offline = PREVIOUS["CLOCK"]["offline"](root, "all-python", RELEASE, 3, 53)
    require(earned.extract(log).encode() == gzip.decompress(accord.PARENT.read_bytes()),
            "changed passive choices and earned purchases")
    require(accord.extract(log).encode() == gzip.decompress(continuation.CONTROLS.read_bytes()),
            "changed matched public offer controls")
    require(continuation.extract(log).encode() == gzip.decompress(step_audit.PRIOR.read_bytes()),
            "changed earlier post-refusal continuations")
    steps = gzip.decompress((HERE.parent / "step-c6d2908" / "receipts.txt.gz").read_bytes())
    require(sha256(steps).hexdigest() == "81a6d18eab44ebd16ee097be9a6be148cef552e5f973e3dd5483b7eba6272aa1"
            and step_audit.extract(log).encode() == steps, "changed public movement checks")
    require(purchase_recheck.extract(log).encode() == gzip.decompress(retry.HISTORY.read_bytes()),
            "changed historical purchase trials")
    text, cities = retry.extract(log), founding.extract(log)
    summary = public(text, cities)
    checks = (root / "development-archive.log").read_text()
    require("Verified 419 files and reproduced all archived chains, reports and derived tables." in checks
            and RELEASE in checks and "AV2_WORKERS=1" in checks, "incomplete development verification")
    return dict(summary, signed=signed, controls=controls, offline_python=offline,
                source_patch_sha256=PATCH), text, cities


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", nargs="?", type=Path, help="Local action_v2 archive parent")
    archive = parser.parse_args().archive
    expected = c.read(HERE / "report.json")
    text, cities = (gzip.decompress((HERE / name).read_bytes()).decode()
                    for name in ("receipts.txt.gz", "founding.txt.gz"))
    if archive is None:
        observed = public(text, cities)
        require(same(observed, {key: expected[key] for key in observed}), "public observations changed")
    else:
        root = archive / INVENTORY
        OLD["inventory"](root, INVENTORY)
        template = Path(__file__).read_text().replace(f'INVENTORY = "{INVENTORY}"', 'INVENTORY = "PENDING"')
        require(template == (root / "verify.template").read_text(), "different verification code")
        for name in ("protocol.md", "report.json", "receipts.txt.gz", "founding.txt.gz", "tables.py",
                     "paths.py", "test_paths.py", "adjacent.py", "test_adjacent.py",
                     "development.py", "test_development.py", "development.json", "development.md", "test_tables.py",
                     "recount.py", "test_recount.py", "check.py", *tables(expected["comparison"], expected["founding"])):
            require(c.sha(root / name) == c.sha(HERE / name), f"publication differs from archive {name}")
        observed, excerpt, panels = evaluate(root, archive)
        require(same(observed, expected) and excerpt == text and panels == cities, "different full report")
    require(same(observed["development"], c.read(HERE / "development.json")), "different review record")
    for name, value in tables(observed["comparison"], observed["founding"]).items():
        require(value.encode() == (HERE / name).read_bytes(), f"different {name}")
    print(json.dumps(dict(forecast=observed["comparison"]["forecast"], pairs=len(observed["independent"]),
                          matched_foundings=sum(row["matched"] for row in observed["founding"]["rows"]),
                          resource_hypothesis=observed["founding"]["forecast"],
                          promotion=observed["promotion"], verified_archive=archive is not None),
                     indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
