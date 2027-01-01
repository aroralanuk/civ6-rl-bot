"""Synthetic fast-suite checks. Never execute a real test command here."""
import json
from pathlib import Path
from subprocess import CompletedProcess
import sys
from threading import Barrier, Lock

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.av2 import fast, offline
sys.path.pop(0)


def roster(accepted=None, task=21):
    return {"schema": "av2.fast/1", "accepted": accepted or [], "task": task}


def test_signed_list_includes_current_task_and_marks_future_pending(tmp_path, monkeypatch):
    monkeypatch.delenv("AV2_FAST_SIGNERS", raising=False)
    doc = roster([20])
    body = json.dumps(doc).encode()
    (tmp_path / "fast.json").write_bytes(body)
    (tmp_path / "fast.json.sig").write_bytes(b"example")
    with pytest.raises(ValueError):
        fast.load(tmp_path)
    monkeypatch.setenv("AV2_FAST_SIGNERS", str(tmp_path / "trusted"))
    (tmp_path / "trusted").touch()

    def verify(argv, **kwargs):
        assert argv[:3] == ["ssh-keygen", "-Y", "verify"]
        assert str(tmp_path / "fast.json.sig") in argv
        assert kwargs["input"] == body
        return CompletedProcess(argv, status)

    monkeypatch.setattr(fast.subprocess, "run", verify)
    status = 1
    with pytest.raises(ValueError):
        fast.load(tmp_path)
    status = 0
    assert fast.load(tmp_path) == doc
    checks, pending = fast.plan(doc, False)
    assert [n for n, _ in checks] == [20, 21, 21]
    assert pending == list(range(22, 50))
    assert "av2_protocol" in checks[1][1] and "v2-lab" in checks[1][1]


def test_valid_signature_cannot_hide_duplicate_declarations(tmp_path, monkeypatch):
    (tmp_path / "fast.json").write_bytes(
        b'{"schema":"av2.fast/1","accepted":[20,22],"accepted":[],"task":21}')
    monkeypatch.setenv("AV2_FAST_SIGNERS", str(tmp_path / "trusted"))
    monkeypatch.setattr(fast.subprocess, "run", lambda argv, **kw: CompletedProcess(argv, 0))
    with pytest.raises(ValueError, match="duplicate"):
        fast.load(tmp_path)


def test_selection_overrides_do_not_reach_the_suite(monkeypatch):
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k one_test")
    monkeypatch.setenv("PYTEST_PLUGINS", "filter_cases")
    monkeypatch.setenv("AV2_WORKERS", "1")

    def execute(argv, **kwargs):
        assert "PYTEST_ADDOPTS" not in kwargs["env"]
        assert "PYTEST_PLUGINS" not in kwargs["env"]
        assert kwargs["env"]["AV2_WORKERS"] == "1"
        return CompletedProcess(argv, 0, "2 passed in 0.1s")

    monkeypatch.setattr(fast.subprocess, "run", execute)
    assert fast.run([(20, fast.python_test("custody"))])[0]["passed"]


@pytest.mark.parametrize("doc", [
    {}, {**roster(), "schema": "av2.fast/9"}, roster([20, 20]), roster([51]),
    roster([], 0), roster([True]), roster(["21"]), {**roster(), "skip": [21]},
])
def test_unknown_incomplete_or_ambiguous_declarations_fail(doc):
    with pytest.raises(ValueError):
        fast.plan(doc, False)


def test_complete_demands_every_component_and_a_real_check():
    with pytest.raises(ValueError):
        fast.plan(roster(), True)
    checks, pending = fast.plan(roster(list(range(20, 49)), 49), True)
    assert not pending
    assert {n for n, _ in checks} == set(range(20, 50))
    for target in ("av2_trace", "av2_executor", "av2_native_paths", "av2_memory_privacy",
                   "av2_paths", "av2_isolation", "av2_studies"):
        assert any(target in argv for _, argv in checks)


@pytest.mark.parametrize("doc", [roster(task=25), roster([25], 26)])
def test_controls_include_the_offline_terminal_audit(doc):
    checks, _ = fast.plan(doc, False)
    assert [argv for task, argv in checks if task == 25] == [
        fast.rust_test("controls"), fast.rust_lib(), fast.python_test("controls")
    ]


def test_attribution_slot_checks_strike_evidence():
    checks, _ = fast.plan(roster(task=27), False)
    assert [argv for task, argv in checks if task == 27] == [
        fast.rust_test("causes"), fast.python_test("causes"), fast.python_test("causes_dispatch"),
        fast.python_test("strike"),
    ]


def test_executor_slot_checks_fixed_prefix_replays():
    checks, _ = fast.plan(roster(task=28), False)
    assert [argv for task, argv in checks if task == 28] == [
        fast.rust_test("executor"), fast.rust_test("native_paths"),
        fast.domain("memory_privacy"), fast.python_test("refresh"),
    ]


@pytest.mark.parametrize("doc", [roster(task=29), roster([29],30)])
def test_intervention_slot_covers_replay_and_purchase_witnesses(doc):
    checks, _ = fast.plan(doc, False)
    assert [argv for task, argv in checks if task == 29] == [
        fast.rust_test("interventions"), fast.rust_test("contrasts"), fast.rust_test("replay"),
        fast.rust_test("menu_trials"), fast.rust_test("opening"), fast.rust_test("replay_variants"),
        fast.rust_test("replay_pairs"),
        fast.python_test("interventions"), fast.python_test("faith"), fast.python_test("faith_attack"),
        fast.python_test("engineering_pairs"), fast.python_test("retention"), fast.python_test("purchase_opening"),
        fast.python_test("trajectories"), fast.python_test("replay_fixture"), fast.python_test("turn_receipts"),
        fast.python_test("execution"), fast.python_test("continuations"), fast.python_test("screen_starts"),
        fast.python_test("screen_control_starts"), fast.python_test("screen_pairs"), fast.python_test("screen_shards"),
        fast.python_test("screen_evidence"),
        fast.python_test("screen_receipts"), fast.python_test("screen_panel"), fast.python_test("screen_cadence"), fast.python_test("replay_variants"),
        fast.python_test("replay_receipts"), fast.python_test("menu_trials"),
        fast.python_test("deployment"), fast.python_test("deployment_effects"),
        fast.python_test("diagnosis_controls"), fast.python_test("refresh_controls"),
        fast.python_test("choice_turn"), fast.python_test("choice_effects"), fast.python_test("choice"),
        fast.python_test("accord"), fast.python_test("war_timing"), fast.python_test("settler_steps"),
        fast.python_test("continuation"), fast.python_test("birth_steps"), fast.python_test("step_audit"),
        fast.python_test("purchase_steps"), fast.python_test("purchase_recheck"),
        fast.python_test("retry_steps"), fast.python_test("retry"), fast.python_test("founding"), fast.python_test("horizon"),
    ]


@pytest.mark.parametrize("kind,code,output", [
    ("cargo", 0, ""), ("cargo", 0, "test result: ok. 0 passed; 0 failed; 1 ignored"),
    ("cargo", 0, "test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.01s"),
    ("cargo", 1, "test result: ok. 1 passed; 0 failed"),
    ("cargo", 0, "test result: ok. 1 passed; 0 failed; 0 ignored; 1 measured; 0 filtered out"),
    ("cargo", 0, "test result: ok. 2 passed; 0 failed; 0 ignored\ntest result: ok. 1 passed; 0 failed; 1 ignored"),
    ("pytest", 0, "1 skipped in 0.11s"), ("pytest", 5, "no tests ran"),
    ("pytest", 0, "0 passed in 0.2s"), ("pytest", 0, "1 xpassed in 0.2s"),
    ("pytest", 0, "1 passed, 1 skipped in 0.12s"),
    ("pytest", 0, "1 skipped, 1 passed in 0.12s"),
    ("pytest", 0, "1 passed, 1 xfailed in 0.12s"),
    ("pytest", 0, "1 passed, 1 xpassed in 0.12s"),
    ("pytest", 0, "2 passed, 1 xfailed, 1 xpassed in 0.12s"),
    ("pytest", 0, "1 passed, 1 error in 0.12s"),
    ("pytest", 0, "1 passed, 1 rerun in 0.12s"),
    ("pytest", 0, "1 passed in 0.12s\n1 skipped in 0.12s"),
    ("pytest", 0, "1 passed, 53 deselected in 0.12s"),
    ("pytest", 0, "53 deselected, 1 passed in 0.12s"),
    ("cargo", 0, "test result: ok. 1 passed; 0 failed; 2 ignored; 3 filtered out"),
])
def test_missing_or_empty_runs_cannot_pass(kind, code, output):
    assert not fast.passed(kind, CompletedProcess([], code, output))


@pytest.mark.parametrize("kind,output", [
    ("cargo", "test result: ok. 2 passed; 0 failed;"),
    ("cargo", "test result: ok. 12 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.42s"),
    ("cargo", "test result: ok. 0 passed; 0 failed; 0 ignored\ntest result: ok. 3 passed; 0 failed; 0 ignored"),
    ("pytest", "12 passed in 0.42s"),
    ("pytest", "12 passed, 2 warnings in 0.42s"),
    ("pytest", "======= 12 passed in 62.10s (0:01:02) ======="),
])
def test_clean_full_suite_outputs_pass(kind, output):
    assert fast.passed(kind, CompletedProcess([], 0, output))


def test_task_25_plan_covers_integration_lib_and_python_safeguards():
    checks, _ = fast.plan(roster(list(range(20, 25)), 25), False)
    task_25 = [argv for n, argv in checks if n == 25]
    assert task_25 == [
        fast.rust_test("controls"),
        fast.rust_lib(),
        fast.python_test("controls"),
    ]
    registered = {argv[-1] for commands in fast.CHECKS.values() for argv in commands}
    for path in sorted((ROOT / "tests/python").glob("test_av2_*.py")):
        rel = str(path.relative_to(ROOT))
        assert rel in registered, f"unregistered AV2 Python test suite: {rel}"


def test_dispatch_runs_every_declared_check_from_any_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    checks, _ = fast.plan(roster([20, 22]), False)
    calls = []

    def execute(argv, **kwargs):
        assert kwargs["cwd"] == ROOT
        calls.append(argv)
        output = "test result: ok. 2 passed; 0 failed;" if argv[0] == "cargo" else "1 passed in 0.1s"
        if len(calls) == 1:
            raise FileNotFoundError("missing runner")
        return CompletedProcess(argv, 0, output)

    monkeypatch.setattr(fast.subprocess, "run", execute)
    report = fast.run(checks)
    assert calls == [argv for _, argv in checks]
    assert [r["passed"] for r in report] == [False, True, True, True]
    assert all(r["seconds"] >= 0 for r in report)


@pytest.mark.parametrize("configured,expected", [(None, 4), ("2", 2), ("1", 1)])
def test_parallel_fixtures_obey_the_budget_and_signed_order(monkeypatch, capsys, configured, expected):
    if configured is None:
        monkeypatch.delenv("AV2_WORKERS", raising=False)
    else:
        monkeypatch.setenv("AV2_WORKERS", configured)
    group = [argv for argv in fast.CHECKS[29] if argv[0] == sys.executable][:8]
    checks = [(29, argv) for argv in group] + [(29, fast.rust_test("opening")), (30, fast.domain("profile"))]
    barrier = Barrier(expected, timeout=3)
    lock = Lock()
    finished = []
    active = peak = 0

    def execute(argv, **kwargs):
        nonlocal active, peak
        if argv[0] == "cargo":
            assert not active and len(finished) == len(group)
            if argv == fast.rust_test("opening"):
                assert kwargs["env"]["RUST_TEST_THREADS"] == "1"
            return CompletedProcess(argv, 0, OK)
        assert "no:cacheprovider" in argv
        assert kwargs["env"]["AV2_WORKERS"] == "1"
        with lock:
            active += 1
            peak = max(peak, active)
        barrier.wait()
        with lock:
            active -= 1
            finished.append(argv)
        return CompletedProcess(argv, int(argv == group[2]), argv[-1] + " 1 passed in 0.1s")

    monkeypatch.setattr(fast.subprocess, "run", execute)
    report = fast.run(checks)
    assert peak == expected and sorted(finished) == sorted(group)
    assert [row["command"] for row in report] == [cmd for _, cmd in checks]
    assert [row["command"] for row in report if not row["passed"]] == [group[2]]
    assert [line.split()[0] for line in capsys.readouterr().err.splitlines()[:8]] == [cmd[-1] for cmd in group]


@pytest.mark.parametrize("bad", ["", "0", "5", "04", "1.5", "auto"])
def test_bad_budget_cannot_start_a_signed_check(monkeypatch, bad):
    monkeypatch.setenv("AV2_WORKERS", bad)
    monkeypatch.setattr(fast.subprocess, "run", lambda *a, **kw: pytest.fail("started a check"))
    with pytest.raises(ValueError, match="AV2_WORKERS"):
        fast.run([(29, fast.rust_test("opening"))])


def test_offline_only_runs_local_fixture_modules(tmp_path, monkeypatch):
    tests = tmp_path / "tests/python"
    tests.mkdir(parents=True)
    for name in ("av2_a", "av2_b", "av2_screen_panel", "other"):
        (tests / f"test_{name}.py").touch()
    monkeypatch.setattr(fast, "ROOT", tmp_path)
    commands = []

    def run(checks):
        commands.extend(checks)
        return [{"passed": ok} for ok in results]

    monkeypatch.setattr(fast, "run", run)
    results = [True, False, True]
    assert offline.main([]) == 1
    assert commands == [(None, fast.python_test(name)) for name in ("screen_panel", "a", "b")]
    commands.clear()
    results = [True]
    assert offline.main(["b"]) == 0
    assert commands == [(None, fast.python_test("b"))]
    for invalid in (["other"], ["a", "a"], ["../a"], ["-k", "b"]):
        with pytest.raises(SystemExit):
            offline.main(invalid)
    assert len(commands) == 1


OK = "test result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out\n"
FINISHED = {"reason": "build-finished", "success": True}
DIAGNOSTIC = {"reason": "compiler-message", "message": {"rendered": "compiler diagnostic\n"}}


@pytest.fixture
def lab(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "workspace"
    package = root / "tools/ttm"
    package.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(fast, "ROOT", root)
    monkeypatch.delenv("CARGO_TARGET_DIR", raising=False)
    checks, _ = fast.plan(roster([21, 23], 43), False)

    def artifact(name):
        path = root / "target/release/deps" / f"{name}-a123456789abcdef"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o700)
        return {
            "reason": "compiler-artifact", "manifest_path": str(package / "Cargo.toml"),
            "package_id": f"path+{package.as_uri()}#civvis-ttm@0.1.0",
            "target": {"kind": ["test"], "name": name,
                       "src_path": str(package / f"tests/{name}.rs")},
            "profile": {"test": True}, "features": ["v2-lab"], "fresh": False,
            "filenames": [str(path)], "executable": str(path),
        }

    return checks, artifact("av2_protocol"), artifact("av2_isolation")


def stub_suite(monkeypatch, records, *, build_code=0, binary=None):
    calls = []

    def execute(argv, **kwargs):
        calls.append((argv, kwargs["cwd"], kwargs["env"]))
        assert not kwargs.get("shell")
        if "--no-run" in argv:
            assert kwargs["stderr"] != fast.subprocess.STDOUT
            if records is None:
                raise FileNotFoundError("cargo")
            output = "\n".join(r if isinstance(r, str) else json.dumps(r) for r in records)
            return CompletedProcess(argv, build_code, output, "cargo progress\n")
        if argv[0] == "cargo":
            return CompletedProcess(argv, 0, OK)
        if argv[0] == fast.sys.executable:
            return CompletedProcess(argv, 0, "1 passed in 0.1s\n")
        return binary(argv) if binary else CompletedProcess(argv, 0, OK)

    monkeypatch.setattr(fast.subprocess, "run", execute)
    return calls


def test_lab_build_once_and_run_exact_binaries_in_signed_order(lab, monkeypatch, capsys):
    checks, first, last = lab
    target = fast.ROOT.parent / "separate target"
    (fast.ROOT / "target").rename(target)
    monkeypatch.setenv("CARGO_TARGET_DIR", str(target))
    monkeypatch.setenv("CARGO_MANIFEST_DIR", "caller")
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k hidden")
    monkeypatch.setenv("PYTEST_PLUGINS", "filter_cases")
    monkeypatch.setenv("AV2_WORKERS", "1")
    for artifact in (first, last):
        path = target / "release/deps" / Path(artifact["executable"]).name
        artifact.update(executable=str(path), filenames=[str(path)])
    # A stale matching binary on disk must never be considered.
    (target / "release/deps/av2_protocol-0000000000000000").touch(mode=0o700)
    library = {"reason": "compiler-artifact", "target": {"kind": ["lib"], "name": "other"}}
    calls = stub_suite(monkeypatch, [library, last, DIAGNOSTIC, first, FINISHED])
    report = fast.run(checks)

    build = ["cargo", "test", "--locked", "--release", "-p", "civvis-ttm", "--features", "v2-lab",
             "--no-run", "--message-format=json", "--test", "av2_protocol",
             "--test", "av2_isolation"]
    package = fast.ROOT / "tools/ttm"
    assert [(cmd, cwd) for cmd, cwd, _ in calls] == [
        (build, fast.ROOT), ([first["executable"]], package),
        (fast.python_test("fast"), fast.ROOT), (fast.CHECKS[23][0], fast.ROOT),
        (fast.domain("isolation"), fast.ROOT), ([last["executable"]], package),
        (fast.python_test("isolation"), fast.ROOT),
    ]
    for _, cwd, env in calls:
        assert not {"PYTEST_ADDOPTS", "PYTEST_PLUGINS"} & env.keys()
        assert env["AV2_WORKERS"] == "1" and env["CARGO_TARGET_DIR"] == str(target)
        if cwd == package:
            assert env["CARGO_MANIFEST_DIR"] == str(package)
            assert env["CARGO_MANIFEST_PATH"] == str(package / "Cargo.toml")
        else:
            assert env["CARGO_MANIFEST_DIR"] == "caller"
    assert [(r["task"], r["command"]) for r in report] == checks
    assert all(r["passed"] and r["seconds"] >= 0 for r in report)
    assert report[0]["build_command"] == build
    assert [r["executable"] for r in report if "executable" in r] == [
        first["executable"], last["executable"]]
    stderr = capsys.readouterr().err
    assert "compiler diagnostic" in stderr and "cargo progress" in stderr
    assert "compiler-artifact" not in stderr


def assert_lab_build_rejected(monkeypatch, checks, records, code=0):
    calls = stub_suite(monkeypatch, records, build_code=code)
    report = fast.run(checks)
    assert [r["passed"] for r in report] == [False, True, True, True, False, True]
    assert all(r["error"] for r in report if not r["passed"])
    assert "--no-run" in calls[0][0]
    assert [cmd for cmd, _, _ in calls[1:]] == [checks[i][1] for i in (1, 2, 3, 5)]


def test_cannot_start_lab_build(lab, monkeypatch):
    checks, _, _ = lab
    assert_lab_build_rejected(monkeypatch, checks, None)


@pytest.mark.parametrize("problem", [
    "failed", "unfinished", "unsuccessful", "missing", "duplicate", "bad record", "bad JSON",
])
def test_bad_lab_build_fails_closed_and_keeps_unrelated_checks(lab, monkeypatch, capsys, problem):
    checks, first, last = lab
    records = [DIAGNOSTIC, first, last, FINISHED]
    if problem == "unfinished":
        records.pop()
    elif problem == "unsuccessful":
        records[-1] = dict(FINISHED, success=False)
    elif problem == "missing":
        records.remove(last)  # Its old executable is still present on disk.
    elif problem == "duplicate":
        records.insert(1, last)
    elif problem == "bad record":
        records.insert(1, {"reason": "compiler-artifact", "target": None})
    elif problem == "bad JSON":
        records.insert(1, "{")
    assert_lab_build_rejected(monkeypatch, checks, records, 101 if problem == "failed" else 0)
    assert "compiler diagnostic" in capsys.readouterr().err


@pytest.mark.parametrize("override", [
    {"manifest_path": "/other/Cargo.toml"}, {"package_id": "other"},
    {"profile": {"test": False}}, {"features": []}, {"filenames": []}, {"executable": None},
    {"target": {"kind": ["bin"]}}, {"target": {"src_path": "/other/av2_isolation.rs"}},
], ids=["manifest", "package", "profile", "features", "filenames", "null", "kind", "source"])
def test_lab_artifact_must_match_signed_target(lab, monkeypatch, override):
    checks, first, last = lab
    if "target" in override:
        last["target"].update(override["target"])
    else:
        last.update(override)
    assert_lab_build_rejected(monkeypatch, checks, [first, last, FINISHED])


@pytest.mark.parametrize("problem", [
    "relative", "external", "wrong name", "symlink", "redirected target",
    "collision", "missing file", "not executable",
])
def test_lab_executable_must_be_distinct_and_under_target(lab, monkeypatch, problem):
    checks, first, last = lab
    path = Path(last["executable"])
    if problem == "relative":
        path = path.relative_to(fast.ROOT)
    elif problem == "external":
        path = path.rename(fast.ROOT.parent / path.name)
    elif problem == "wrong name":
        path = path.rename(path.with_name("av2_other-a123456789abcdef"))
    elif problem == "symlink":
        path.symlink_to(path.rename(fast.ROOT.parent / path.name))
    elif problem == "redirected target":
        target = fast.ROOT / "target"
        target.symlink_to(target.rename(fast.ROOT.parent / "other"), target_is_directory=True)
    elif problem == "collision":
        path.unlink()
        path.hardlink_to(first["executable"])
    elif problem == "missing file":
        path.unlink()
    elif problem == "not executable":
        path.chmod(0o600)
    last.update(executable=str(path), filenames=[str(path)])
    assert_lab_build_rejected(monkeypatch, checks, [first, last, FINISHED])


@pytest.mark.parametrize("code,output", [
    (None, ""), (1, OK), (0, ""), (0, "test result: ok. 0 passed; 0 failed"),
    (0, OK.replace("0 ignored", "1 ignored")), (0, OK.replace("0 filtered", "1 filtered")),
    (0, "3 passed in 0.1s"),
], ids=["spawn", "nonzero", "empty", "zero", "ignored", "filtered", "wrong harness"])
def test_each_lab_binary_must_pass_unfiltered(lab, monkeypatch, capsys, code, output):
    checks, first, last = lab

    def binary(argv):
        if argv == [first["executable"]]:
            if code is None:
                raise FileNotFoundError(argv[0])
            return CompletedProcess(argv, code, output)
        return CompletedProcess(argv, 0, OK)

    calls = stub_suite(monkeypatch, [first, last, FINISHED], binary=binary)
    report = fast.run(checks)
    assert [r["passed"] for r in report] == [False, True, True, True, True, True]
    assert "av2_protocol" in report[0]["error"]
    assert report[0]["error"] in capsys.readouterr().err.splitlines()
    assert [cmd for cmd, cwd, _ in calls if cwd != fast.ROOT] == [
        [first["executable"]], [last["executable"]]]


def test_lab_rejects_artifact_replaced_between_checks(lab, monkeypatch):
    checks, first, last = lab

    def binary(argv):
        path = Path(last["executable"])
        path.rename(path.with_suffix(".old"))
        path.touch(mode=0o700)
        return CompletedProcess(argv, 0, OK)

    calls = stub_suite(monkeypatch, [first, last, FINISHED], binary=binary)
    report = fast.run(checks)
    assert [r["passed"] for r in report] == [True, True, True, True, False, True]
    assert [last["executable"]] not in [cmd for cmd, _, _ in calls]


@pytest.mark.parametrize("doc", [roster(task=26), roster([26], 27)])
def test_reference_slot_covers_the_offline_batch_comparison(doc):
    checks, _ = fast.plan(doc, False)
    assert [argv for task, argv in checks if task == 26] == [
        fast.rust_test("reference"), fast.python_test("reference"), fast.python_test("boundary"),
        fast.python_test("reference_effects"),
    ]


@pytest.mark.parametrize(("task", "target"), [
    (28, "executor"), (28, "native_paths"), (28, "memory_privacy"), (29, "opening"),
])
def test_control_runs_serially_with_all_constructor_markers(monkeypatch, task, target):
    # Keep constructor ordering and diagnostics local to the signed targets.
    monkeypatch.setenv("RUST_TEST_THREADS", "8")
    monkeypatch.setenv("RUST_TEST_NOCAPTURE", "0")
    calls = stub_suite(monkeypatch, [])
    command = fast.domain(target) if target == "memory_privacy" else fast.rust_test(target)
    assert command in fast.CHECKS[task]
    checks = [(task, command), (29, fast.python_test("purchase_opening"))]
    assert all(r["passed"] for r in fast.run(checks))
    assert [(env["RUST_TEST_THREADS"], env["RUST_TEST_NOCAPTURE"])
            for _, _, env in calls] == [("1", "1"), ("8", "0")]


def test_purchase_rollout_inference_retains_the_codec_gate():
    assert fast.CHECKS[35] == [fast.domain("codec"), fast.python_test("purchase_rollouts")]
