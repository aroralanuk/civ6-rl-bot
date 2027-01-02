"""Run the focused tests for the coordinator's signed task list.

OUT/fast.json is {"schema":"av2.fast/1","accepted":[20,22],"task":21}.
Sign its exact bytes with ssh-keygen -Y sign -n av2.fast -f KEY fast.json.
AV2_FAST_SIGNERS names the trusted allowed_signers file (identity coordinator).
Only the fixed test targets below can be dispatched. Supply a test wheel and
custody-approved fixtures before declaring components that require them.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from itertools import groupby
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from .workers import worker_count

ROOT = Path(__file__).resolve().parents[2]
PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]


def python_test(name):
    return [*PYTEST, f"tests/python/test_av2_{name}.py"]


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
    26: [rust_test("reference"), python_test("reference"), python_test("boundary"),
         python_test("reference_effects")],
    27: [rust_test("causes"), python_test("causes"), python_test("causes_dispatch"), python_test("strike")],
    # The independent CIVVIS control adds four starts after the executor's
    # 22, seats 0 and 1 on 100123 followed by the same seats on 100139.
    # One additional start on 100123 checks stale-sighting privacy (27 total).
    28: [rust_test("executor"), rust_test("native_paths"), domain("memory_privacy"), python_test("refresh")],
    # Task 29 uses 58 engineering starts. Replay uses 100123 once and the
    # menu trial runs N with L, L, V, V, R, R per seat on that map (24).
    # Opening uses seats 0 and 1 on 100123 then 100139 (4), followed by
    # the same keys with M and the one-offer menu interleaved (8).
    # All replay filters share one fixture on 100123 (1). Then N and U
    # reset separately per comparison, on 100123 with seat 0 then 1.
    # Per seat run Basic (U, no endpoints, no Q), then Random (U, two
    # replications). This contributes 2 x 5 x 2 = 20 independent starts.
    29: [rust_test("interventions"), rust_test("contrasts"), rust_test("replay"),
         rust_test("menu_trials"), rust_test("opening"), rust_test("replay_variants"),
         rust_test("replay_pairs"),
         python_test("interventions"), python_test("faith"), python_test("faith_attack"),
         python_test("engineering_pairs"), python_test("retention"), python_test("purchase_opening"),
         python_test("trajectories"), python_test("replay_fixture"), python_test("turn_receipts"),
         python_test("execution"), python_test("continuations"), python_test("screen_starts"),
         python_test("screen_control_starts"), python_test("screen_pairs"), python_test("screen_shards"),
         python_test("screen_evidence"),
         python_test("screen_receipts"), python_test("screen_panel"), python_test("screen_cadence"), python_test("replay_variants"),
         python_test("replay_receipts"), python_test("menu_trials"),
         python_test("deployment"), python_test("deployment_effects"),
         python_test("diagnosis_controls"), python_test("refresh_controls"),
         python_test("choice_turn"), python_test("choice_effects"), python_test("choice"),
         python_test("accord"), python_test("war_timing"), python_test("settler_steps"),
         python_test("continuation"), python_test("birth_steps"), python_test("step_audit"),
         python_test("purchase_steps"), python_test("purchase_recheck"),
         python_test("retry_steps"), python_test("retry"), python_test("founding"), python_test("horizon")],
    30: [domain("profile")],
    31: [domain("placement")],
    32: [domain("movement"), rust_test("paths")],
    33: [domain("economy")],
    34: [domain("support")],
    35: [domain("codec"), python_test("purchase_rollouts")],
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
        raise ValueError("duplicate JSON field")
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


def _identity(path):
    stat = path.lstat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _lab_artifacts(result, names, target):
    """Only use test artifacts reported by this invocation, never scan target/."""
    records = {}
    finished = None
    for line in result.stdout.splitlines():
        record = json.loads(line, object_pairs_hook=_unique)
        if finished is not None:
            raise ValueError("unexpected output after Cargo build-finished")
        reason = record["reason"]
        if reason == "compiler-message":
            message = record["message"]
            print((message.get("rendered") or message["message"]).rstrip(), file=sys.stderr)
        elif reason == "build-finished":
            finished = record["success"] is True
        elif reason == "compiler-artifact":
            name = record["target"]["name"]
            if name in names:
                if name in records:
                    raise ValueError(f"duplicate Cargo artifact for {name}")
                records[name] = record
    if result.returncode or not finished:
        raise ValueError(f"unsuccessful or incomplete Cargo build (exit {result.returncode})")
    missing = set(names) - records.keys()
    if missing:
        raise ValueError(f"missing Cargo test artifacts: {sorted(missing)}")
    # Treat Cargo package IDs as opaque and bind the package to its manifest below.
    packages = {record["package_id"] for record in records.values()}
    if len(packages) != 1 or not all(isinstance(p, str) and p for p in packages):
        raise ValueError("inconsistent Cargo package IDs for lab tests")

    package = ROOT / "tools/ttm"
    if target.is_symlink():
        raise ValueError(f"redirected Cargo target directory: {target}")
    deps = target.resolve() / "release/deps"
    artifacts = {}
    seen = set()
    for name, record in records.items():
        exe = record["executable"]
        if (record["manifest_path"] != str(package / "Cargo.toml")
                or record["target"]["kind"] != ["test"]
                or record["target"]["src_path"] != str(package / f"tests/{name}.rs")
                or record["profile"]["test"] is not True or record["features"] != ["v2-lab"]
                or not isinstance(exe, str) or not isinstance(record["filenames"], list)
                or exe not in record["filenames"]):
            raise ValueError(f"invalid Cargo test artifact for {name}")
        path = Path(exe)
        if (str(path) != exe or path.parent not in (target / "release/deps", deps)
                or not re.fullmatch(rf"{re.escape(name)}-[0-9a-f]+", path.name)
                or path.resolve(strict=True) != deps / path.name
                or not path.is_file() or not os.access(path, os.X_OK)):
            raise ValueError(f"invalid Cargo test executable for {name}: {exe!r}")
        identity = _identity(path)
        if identity[:2] in seen:
            raise ValueError(f"shared Cargo test executable for {name}")
        seen.add(identity[:2])
        artifacts[name] = (path, identity)
    return artifacts


def _build_lab(command, names, env):
    if len(set(names)) != len(names):
        raise ValueError("duplicate lab test target")
    result = subprocess.run(command, cwd=ROOT, env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.stderr:
        print(result.stderr.removesuffix("\n"), file=sys.stderr)
    try:
        return _lab_artifacts(result, names, ROOT / env.get("CARGO_TARGET_DIR", "target"))
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError(f"malformed Cargo record: {error}") from error


def run(checks):
    report = []
    workers = worker_count()
    # A signed target cannot be narrowed by the invoking shell's test filters.
    env = os.environ.copy()
    for name in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS"):
        env.pop(name, None)
    fixture_env = dict(env, AV2_WORKERS="1", PYTHONDONTWRITEBYTECODE="1", RAYON_NUM_THREADS="1",
                       OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", VECLIB_MAXIMUM_THREADS="1")
    # Each Cargo invocation refreshes the ttm provenance stamp and relinks.
    # Share only compilation. Keep every declared command and verdict in order.
    checks = list(checks)
    prefix = rust_test("")[:-2]
    lab = [argv for _, argv in checks
           if argv[:-1] == [*prefix, "--test"] and argv[-1].startswith("av2_")]
    artifacts = None

    def execute(check):
        nonlocal artifacts
        task, argv = check
        start = time.monotonic()
        row = {"task": task, "command": argv, "passed": False}
        output = ""
        try:
            command, cwd, child_env = argv, ROOT, env
            if argv[:-1] == PYTEST:
                child_env = fixture_env
            elif len(lab) > 1 and argv in lab:
                if artifacts is None:
                    artifacts = {}  # A failed build must not be retried or partially executed.
                    names = [target[-1] for target in lab]
                    build = [*prefix, "--no-run", "--message-format=json"]
                    for name in names:
                        build.extend(["--test", name])
                    row["build_command"] = build
                    artifacts = _build_lab(build, names, env)
                if not artifacts:
                    raise ValueError("shared lab build failed")
                path, identity = artifacts[argv[-1]]
                if _identity(path) != identity:
                    raise ValueError(f"Cargo test executable changed: {path}")
                row["executable"] = str(path)
                command, cwd = [str(path)], ROOT / "tools/ttm"
                child_env = dict(env, CARGO_MANIFEST_DIR=str(cwd),
                                 CARGO_MANIFEST_PATH=str(cwd / "Cargo.toml"))
                print(f"Running {path}", file=sys.stderr)
            if argv in (rust_test("executor"), rust_test("native_paths"),
                        domain("memory_privacy"), rust_test("opening")):
                # Preserve the order in the reservation and emit start markers.
                child_env = dict(child_env, RUST_TEST_THREADS="1", RUST_TEST_NOCAPTURE="1")
            result = subprocess.run(command, cwd=cwd, env=child_env, text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            output = result.stdout
            row["passed"] = passed(argv[0], result)
            if "executable" in row and not row["passed"]:
                reason = (f"exit {result.returncode}" if result.returncode
                          else "missing, empty or filtered test result")
                raise ValueError(f"{argv[-1]}: {reason}")
        except (OSError, ValueError, RuntimeError) as error:
            row["error"] = str(error)
        row["seconds"] = time.monotonic() - start
        return row, output

    # Only adjacent Python fixtures in one task may overlap. Drain the batch in
    # declaration order before any other task, build, or constructor can run.
    def batch_key(check):
        task, argv = check
        return task, argv[:-1] == PYTEST

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for (_, fixtures), batch in groupby(checks, batch_key):
            dispatch = pool.map if fixtures and workers > 1 else map
            for row, output in dispatch(execute, batch):
                if output:
                    print(output.removesuffix("\n"), file=sys.stderr)
                if "error" in row:
                    print(row["error"], file=sys.stderr)
                report.append(row)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--complete", action="store_true")
    args = parser.parse_args()
    try:
        checks, pending = plan(load(args.root), args.complete)
        start = time.monotonic()
        report = run(checks)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps({"pending": pending, "checks": report, "seconds": time.monotonic() - start}))
    return 0 if report and all(r["passed"] for r in report) else 1


if __name__ == "__main__":
    sys.exit(main())
