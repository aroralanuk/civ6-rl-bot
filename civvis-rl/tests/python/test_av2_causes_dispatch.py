"""Synthetic Task 27 coordination with a real fixture ledger and no games."""
import sys
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.av2 import causes as c, causes_dispatch as guard, custody
sys.path.pop(0)


@pytest.fixture
def trial(tmp_path, monkeypatch):
    root = tmp_path / "attempt"
    custody.prepare(root, fixture=True)
    ledger = custody.Ledger(root, fixture=True)
    engineering = [custody.Use("engineering", 100123)] * 4
    ledger.reserve("task27/engineering", engineering)
    ledger.actual("task27/engineering", engineering)
    lab = tmp_path / "target/release/v2lab"
    lab.parent.mkdir(parents=True)
    lab.write_bytes(b"test executable")
    build = dict(repo_commit="1"*40, binary_sha256=c.sha(lab), cargo_lock_sha256="2"*64,
                 civvis_lock_sha256="3"*64, clean=True, submodule_clean=True, profile="release",
                 features=c.FEATURES, civvis_commit=c.PIN)
    source = dict(head=build["repo_commit"], pin=c.PIN, simulator=c.PIN, gitlink=c.PIN, dirty="",
                  simulator_dirty="", cargo_lock=build["cargo_lock_sha256"], simulator_lock=build["civvis_lock_sha256"])
    (tmp_path / "revision").write_text(source["head"])
    (tmp_path / "build-lab.log").write_text("Finished `release` profile")
    (root / "protocol.json").write_bytes(c.compact(dict(initializer=build)))
    (tmp_path / "engineering").mkdir()
    log = tmp_path / "engineering/stdout.log"
    log.write_bytes(b"synthetic tests")
    verified = dict(source=source, ledger=c.sha(ledger.path), log=c.sha(log))
    (log.parent / "verified.json").write_bytes(c.compact(verified))
    preview = tmp_path / "preview.json"
    preview.write_bytes(c.compact(dict(build=build, workers=4)))
    monkeypatch.chdir(c.ROOT)
    monkeypatch.setenv("CARGO_TARGET_DIR", str(tmp_path / "target"))
    monkeypatch.setenv("RAYON_NUM_THREADS", "1")
    monkeypatch.setenv("RUST_MIN_STACK", "33554432")
    monkeypatch.setattr(guard, "SPLIT", c.sha(root / "split.json"))
    monkeypatch.setattr(guard.b, "campaign", lambda path: ledger)
    monkeypatch.setattr(guard.b, "source", lambda rl, rev: source)
    monkeypatch.setattr(guard.reference, "audit", lambda path: dict(cases=1800, scripted=200))
    monkeypatch.setattr(c, "check_plan", lambda root, path, binary, workers: c.sha(path))
    monkeypatch.setattr(guard.sp, "check_output", lambda cmd: preview.read_bytes())
    return tmp_path, preview, ledger


def test_guard_checks_reviewed_bytes_before_any_reservation(trial, monkeypatch):
    directory, preview, ledger = trial
    before = c.sha(ledger.path)
    assert guard.run(directory, preview, 4) == c.sha(preview)
    for n in (1, 2, 5, True):
        with pytest.raises(ValueError):
            guard.run(directory, preview, n, execute=True)
    monkeypatch.setattr(guard.sp, "check_output", lambda cmd: b"stale")
    with pytest.raises(ValueError, match="preview"):
        guard.run(directory, preview, 4, execute=True)
    assert not (directory / "dev").exists() and c.sha(ledger.path) == before


def test_guard_and_preview_share_the_worker_default(trial, monkeypatch, capsys):
    directory, preview, ledger = trial
    before = c.sha(ledger.path)
    argv = ["causes_dispatch", "--trial", str(directory), "--preview", str(preview)]
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.delenv("AV2_WORKERS", raising=False)
    monkeypatch.delenv("RAYON_NUM_THREADS")
    monkeypatch.delenv("RUST_MIN_STACK")
    guard.main()
    assert capsys.readouterr().out.strip() == c.sha(preview)
    monkeypatch.setenv("AV2_WORKERS", "2")
    with pytest.raises(ValueError, match="worker"):
        guard.main()
    monkeypatch.setattr(sys, "argv", argv + ["--workers", "4"])
    guard.main()
    assert capsys.readouterr().out.strip() == c.sha(preview)
    monkeypatch.setenv("RAYON_NUM_THREADS", "4")
    with pytest.raises(ValueError, match="one thread per map"):
        guard.main()
    assert c.sha(ledger.path) == before and not (directory / "dev").exists()


@pytest.mark.parametrize("failure", [None, "exit", "missing", "stdout", "report"])
def test_guard_never_retries_or_closes_from_a_projection(trial, monkeypatch, failure):
    monkeypatch.delenv("AV2_WORKERS", raising=False)
    directory, preview, ledger = trial
    root = directory / "attempt"
    run = c.sha(preview)
    dest = root / "causes" / run
    calls = []

    def launch(cmd, *, stdout, stderr):
        calls.append(cmd)
        assert cmd[1:] == ["causes", "--root", str(root), "--workers", "4"]
        rows = list(c.lines(ledger.path))
        assert len(rows) == 53
        for seed, row in zip(c.PANEL, rows[3:], strict=True):
            assert row["event"] == "plan" and row["id"] == f"task27/dev/{run}/{seed}"
            assert row["uses"] == [asdict(custody.Use("dev", seed))] * 12
        dest.mkdir(parents=True)
        (dest / "run.json").write_bytes(preview.read_bytes())
        for seed, starts in c.by_map(c.schedule()).items():
            data = "".join(f"av2_controls start {s['seed']} {s['stage']} seat={s['seat']} "
                           f"fog={str(s['fog']).lower()}\n" for s in starts).encode()
            if failure == "missing" and seed == 10049:
                data = data.split(b"\n", 1)[1]
            (dest / f"{seed}.stderr").write_bytes(data)
            stderr.write(data)
            (dest / str(seed)).mkdir()
            payload = c.compact(dict(seed=seed)) + b"\n"
            (dest / str(seed) / "outcomes.jsonl").write_bytes(payload)
            stdout.write(payload)
        if failure == "stdout":
            stdout.write(b"extra")
        return SimpleNamespace(returncode=int(failure == "exit"))

    def report(path):
        ledger.reconcile()
        assert path == root and len(list(c.lines(ledger.path))) == 103
        assert c.constructor_receipt(root, dest, c.read(preview)["build"])["workers"] == 4
        return dict(blockers=int(failure == "report"), run_sha256=run)

    def strict_evidence(attempt, directory, workers):
        assert (attempt, directory, workers) == (root, dest, 4)
        return dict(pairs=200)

    monkeypatch.setattr(guard.sp, "run", launch)
    monkeypatch.setattr(c, "report", report)
    monkeypatch.setattr(guard, "strict_evidence", strict_evidence)
    if failure:
        with pytest.raises(ValueError):
            guard.run(directory, preview, execute=True)
        if failure != "report":
            with pytest.raises(ValueError, match="missing actual uses"):
                ledger.reconcile()
    else:
        assert guard.run(directory, preview, execute=True) == run
        ledger.reconcile()
    assert (directory / "dev/verified.json").exists() == (failure is None)
    with pytest.raises(ValueError):
        guard.run(directory, preview, 4, execute=True)
    assert len(calls) == 1


def test_independent_map_audit_checks_both_seats_and_refuses_drift(tmp_path, monkeypatch):
    seed = c.PANEL[0]
    rows = [(dict(key=key), [dict(after={})]) for key in c.map_keys(seed)]
    historical = {c.case(key):{} for key in c.map_keys(seed, fog_only=True)}
    monkeypatch.setattr(c, "map_shard", lambda path, seed: iter(rows))
    monkeypatch.setattr(c, "common", lambda *args: None)
    monkeypatch.setattr(c, "inspect_m", lambda *args: dict(melee={"unit_missing":1, "other":2}))
    monkeypatch.setattr(c, "historical_difference", lambda *args: {})
    assert guard.verify_map(tmp_path, {}, seed, historical.copy()) == dict(
        pairs=4, events=4, fog_misses=6, fog_missing=2)
    monkeypatch.setattr(c, "historical_difference", lambda row, *args: row["key"]["seat"] == 1)
    with pytest.raises(ValueError, match="historical effect"):
        guard.verify_map(tmp_path, {}, seed, historical.copy())


def fixture_map(directory, spec, seed, historical):
    # A top-level function so the test exercises the same spawn/pickle path.
    assert directory.name == "run" and spec["workers"] == 2
    assert set(historical) == {(seed, 0, "fog"), (seed, 1, "fog")}
    if (directory / str(seed) / "bad").exists():
        raise ValueError("worker found drift")
    return dict(pairs=4, events=seed)


def test_strict_pool_checks_every_map_and_propagates_failures(tmp_path, monkeypatch):
    dest = tmp_path / "causes"
    run = dest / "run"
    for seed in c.PANEL:
        (run / str(seed)).mkdir(parents=True)
    (run / "run.json").write_bytes(c.compact(dict(workers=2, build={})))
    (dest / "chains.jsonl").write_bytes(b"fixture")
    receipt = dict(workers=2)
    matrix = dict(run_sha256=run.name, constructor_receipt=receipt, integrity="verified", acceptance="HOLD",
                  confirmation="HOLD", blockers=[], historical_blockers=[], chains_sha256=c.sha(dest / "chains.jsonl"))
    (dest / "matrix.json").write_bytes(c.compact(matrix))
    monkeypatch.setattr(c, "constructor_receipt", lambda *args: receipt)
    monkeypatch.setattr(guard, "verify_map", fixture_map)
    assert guard.strict_evidence(tmp_path, run, 2) == dict(pairs=200, events=sum(c.PANEL))
    (run / "10049/bad").touch()
    with pytest.raises(ValueError, match="worker found drift"):
        guard.strict_evidence(tmp_path, run, 2)
    (dest / "chains.jsonl").write_bytes(b"changed")
    with pytest.raises(ValueError, match="blocked or changed"):
        guard.strict_evidence(tmp_path, run, 2)
