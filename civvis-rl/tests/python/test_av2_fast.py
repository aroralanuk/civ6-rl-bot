"""Synthetic fast-suite checks. Never execute a real test command here."""
import importlib.util
import json
from pathlib import Path
from subprocess import CompletedProcess

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("av2_fast", ROOT / "scripts/av2/fast.py")
fast = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fast)


def roster(accepted=None, task=21):
    return {"schema": "av2.fast/1", "accepted": accepted or [], "task": task}


def test_signed_list_includes_current_task_and_marks_future_pending(tmp_path, monkeypatch):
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
    for target in ("av2_trace", "av2_executor", "av2_paths", "av2_isolation", "av2_studies"):
        assert any(target in argv for _, argv in checks)


@pytest.mark.parametrize("doc", [roster(task=25), roster([25], 26)])
def test_controls_include_the_offline_terminal_audit(doc):
    checks, _ = fast.plan(doc, False)
    assert [argv for task, argv in checks if task == 25] == [
        fast.rust_test("controls"), fast.python_test("controls")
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
