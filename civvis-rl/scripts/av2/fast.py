"""Run the focused tests for the coordinator's signed task list.

OUT/fast.json is {"schema":"av2.fast/1","accepted":[20,22],"task":21}.
Sign its exact bytes with ssh-keygen -Y sign -n av2.fast -f KEY fast.json.
AV2_FAST_SIGNERS names the trusted allowed_signers file (identity coordinator).
Only the fixed test targets below can be dispatched. Supply a test wheel and
custody-approved fixtures before declaring components that require them.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]


def python_test(name):
    return [sys.executable, "-m", "pytest", "-q", f"tests/python/test_av2_{name}.py"]


def rust_test(name, package="ttm", features="v2-lab"):
    return ["cargo", "test", "--locked", "--release", "-p", f"civvis-{package}",
            "--features", features, "--test", f"av2_{name}"]


def rust_lib(package="ttm", features="v2-lab"):
    return ["cargo", "test", "--locked", "--release", "-p", f"civvis-{package}",
            "--features", features, "--lib"]


def domain(name):
    return rust_test(name, "domination", "testing")


# One command per target so an empty target cannot hide behind another's tests.
CHECKS = {
    20: [python_test("custody")],
    21: [rust_test("protocol"), python_test("fast")],
    22: [python_test("gates")],
    23: [rust_test("trace", "env", "trace,audit,testing")],
    24: [python_test("baseline")],
    25: [rust_test("controls"), rust_lib(), python_test("controls")],
    26: [rust_test("reference"), python_test("reference")],
    27: [rust_test("causes"), python_test("causes")],
    28: [rust_test("executor")],
    29: [rust_test("interventions"), python_test("interventions")],
    30: [domain("profile")],
    31: [domain("placement")],
    32: [domain("movement"), rust_test("paths")],
    33: [domain("economy")],
    34: [domain("support")],
    35: [domain("codec")],
    36: [rust_test("screen"), python_test("screen")],
    37: [rust_test("samples"), python_test("samples")],
    38: [python_test("heads")],
    39: [python_test("select"), domain("selected")],
    40: [rust_test("version", "env", "testing"), domain("profile")],
    41: [python_test("bindings"), python_test("adapters")],
    42: [python_test("policy")],
    43: [domain("isolation"), rust_test("isolation"), python_test("isolation")],
    44: [rust_test("scenarios"), python_test("scenarios")],
    45: [python_test("learning")],
    46: [python_test("bench")],
    47: [python_test("throughput")],
    48: [domain("props"), python_test("stateful")],
    49: [rust_test("studies"), python_test("studies")],
}


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate fast.json field")
    return obj


def load(root):
    signers = os.environ.get("AV2_FAST_SIGNERS")
    if not signers:
        raise ValueError("set AV2_FAST_SIGNERS to the trusted allowed_signers file")
    body = (root / "fast.json").read_bytes()
    result = subprocess.run(
        ["ssh-keygen", "-Y", "verify", "-f", signers, "-I", "coordinator",
         "-n", "av2.fast", "-s", str(root / "fast.json.sig")],
        input=body, stdout=subprocess.DEVNULL,
    )
    if result.returncode:
        raise ValueError("invalid fast.json signature")
    return json.loads(body, object_pairs_hook=_unique)


def plan(doc, complete):
    if (not isinstance(doc, dict) or set(doc) != {"schema", "accepted", "task"}
            or doc["schema"] != "av2.fast/1" or not isinstance(doc["accepted"], list)):
        raise ValueError("expected an av2.fast/1 task list")
    tasks = [*doc["accepted"], doc["task"]]
    if (any(type(n) is not int or not CHECKS.get(n) for n in tasks)
            or len(tasks) != len(set(tasks))):
        raise ValueError("unknown, repeated or unimplemented task")
    pending = sorted(set(range(20, 50)) - set(tasks))
    if complete and pending:
        raise ValueError(f"missing required tasks {pending}")
    return [(n, argv) for n in sorted(tasks) for argv in CHECKS[n]], pending


def passed(kind, result):
    if result.returncode != 0:
        return False
    out = result.stdout or ""
    if kind == "cargo":
        summaries = re.findall(r"^test result: (.*)$", out, re.MULTILINE)
        if not summaries:
            return False
        total = 0
        for summary in summaries:
            match = re.fullmatch(
                r"ok\. (\d+) passed; 0 failed(?:; 0 ignored)?(?:; 0 measured)?"
                r"(?:; 0 filtered out)?(?:; finished in [\d.]+s)?;?",
                summary.strip(),
            )
            if not match:
                return False
            total += int(match.group(1))
        return total > 0
    if re.search(
        r"\b[1-9]\d* (?:deselected|errors?|failed|filtered out|ignored|measured|reruns?|skipped|xfailed|xpassed)\b",
        out,
    ):
        return False
    lines = [line.strip() for line in out.splitlines() if line.strip()]
    if not lines:
        return False
    return bool(re.fullmatch(
        r"(?:[^,]*[\s=])?[1-9]\d* passed(?:, [1-9]\d* warnings?)? in [\d.]+s(?:\s*\([^)]+\))?[\s=]*",
        lines[-1],
    ))


def run(checks):
    report = []
    # A signed target cannot be narrowed by the invoking shell's test filters.
    env = os.environ.copy()
    for name in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS"):
        env.pop(name, None)
    for task, argv in checks:
        start = time.monotonic()
        try:
            result = subprocess.run(argv, cwd=ROOT, env=env, text=True, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT)
            print(result.stdout, file=sys.stderr, end="")
            ok = passed(argv[0], result)
        except OSError as error:
            print(error, file=sys.stderr)
            ok = False
        report.append({"task": task, "command": argv, "passed": ok,
                       "seconds": time.monotonic() - start})
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--complete", action="store_true")
    args = parser.parse_args()
    try:
        checks, pending = plan(load(args.root), args.complete)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    start = time.monotonic()
    report = run(checks)
    print(json.dumps({"pending": pending, "checks": report, "seconds": time.monotonic() - start}))
    return 0 if report and all(r["passed"] for r in report) else 1


if __name__ == "__main__":
    sys.exit(main())
