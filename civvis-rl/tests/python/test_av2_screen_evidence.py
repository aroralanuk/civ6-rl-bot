"""Closed synthetic Screen1 trees only. No campaign, roster or constructors."""
from hashlib import sha256
from itertools import groupby, islice

import pytest

from scripts.av2 import causes, screen_evidence, screen_shards
from test_av2_screen_shards import _case, _seal
from test_av2_screen_starts import PREFIX, PREVIEW, SEEDS, _wire, markers, specs


@pytest.fixture(scope="module")
def bindings(markers):
    stderr = _wire(markers)
    assert sha256(stderr).hexdigest() == PREVIEW["markers_sha256"]
    return dict(seeds=SEEDS, stderr=stderr, build_sha256=causes.digest(PREVIEW["build"]),
                protocol_sha256=PREVIEW["protocol_sha256"], split_sha256=PREVIEW["split_sha256"],
                inputs_sha256={})


@pytest.fixture
def directory(tmp_path, specs):
    root = tmp_path / "interventions"
    root.mkdir()
    for run, spec in specs.items():  # reverse dispatch order
        folder = root / run
        folder.mkdir()
        (folder / "run.json").write_bytes(causes.compact(spec))
        for seed in SEEDS:
            (folder / str(seed)).mkdir()
    return root


def _executors(markers):
    for line in islice(markers, 1, None, 2):
        yield causes.decode(line.removeprefix(PREFIX))


def _write_shard(path, cases):
    for name, records in (("uses", (k for k, _, _ in cases)),
                          ("outcomes", (r for _, r, _ in cases)),
                          ("events", (e for _, _, events in cases for e in events))):
        (path / f"{name}.jsonl").write_bytes(b"".join(causes.compact(r) + b"\n" for r in records))
    (path / "samples.jsonl").touch()
    _seal(path)


@pytest.fixture
def closed(directory, specs, markers):
    # Derive the shard records from the Rust-committed marker order, independently
    # of screen_starts.project. Hold at most one synthetic map while writing.
    for (run, seed), group in groupby(_executors(markers), lambda m: (m["run_sha256"], m["key"]["seed"])):
        path = directory / run / str(seed)
        cases = [_case(m["key"], run, specs[run]["design"], reset=False) for m in group]
        _write_shard(path, cases)
    return directory


def test_full_serial_grid_delivers_each_pair_then_returns_counts(closed, specs, markers, bindings):
    expected = _executors(markers)

    def check(run, spec, use, row, events):
        marker = next(expected)
        assert run == marker["run_sha256"] and spec == specs[run]
        assert (use, row, events) == _case(marker["key"], run, spec["design"], reset=False)

    result = screen_evidence.verify(closed, **bindings, check_pair=check)
    assert next(expected, None) is None
    assert result == dict(runs=112, shards=1344, pairs=4032, starts=8064)


def test_final_checksum_failure_after_all_callbacks_aborts_the_sweep(closed, specs, bindings):
    # The final event still decodes identically. Only its byte checksum changes.
    path = closed / max(specs) / str(SEEDS[-1]) / "events.jsonl"
    path.write_bytes(path.read_bytes()[:-1] + b" \n")
    seen = 0

    def count(*_):
        nonlocal seen
        seen += 1

    with pytest.raises(ValueError, match="checksum"):
        screen_evidence.verify(closed, **bindings, check_pair=count)
    assert seen == 4032


@pytest.fixture
def unopened(monkeypatch):
    def unexpected(*_):
        pytest.fail("opened a shard before accepting the tree, commitments and complete log")

    monkeypatch.setattr(screen_shards, "iter_shard", unexpected)


@pytest.mark.parametrize("change", [
    dict(build_sha256="1"*64), dict(protocol_sha256="2"*64), dict(split_sha256="3"*64),
    dict(inputs_sha256={"unexpected": "4"*64}), dict(seeds=SEEDS[::-1]),
    dict(seeds=SEEDS[:-1] + (SEEDS[-1] + 1,)),
])
def test_external_commitments_are_required_even_for_consistent_runs(directory, bindings, unopened, change):
    with pytest.raises(ValueError):
        screen_evidence.verify(directory, **dict(bindings, **change))


@pytest.mark.parametrize("fault", ["missing_final", "swapped", "extra"])
def test_verify_the_full_physical_log_first(directory, bindings, markers, unopened, fault):
    lines = markers.copy()
    if fault == "missing_final":
        lines.pop()
    elif fault == "swapped":
        lines[-2:] = lines[-2:][::-1]
    else:
        lines.append(lines[0])
    with pytest.raises(ValueError, match="constructor marker"):
        screen_evidence.verify(directory, **dict(bindings, stderr=_wire(lines)))


@pytest.mark.parametrize("fault", [
    "partial_root", "missing_run", "extra_run", "extra_file", "renamed_run", "partial_run", "extra_in_run",
    "missing_map", "partial_map", "extra_map", "file_for_map", "missing_manifest", "directory_for_manifest",
    "noncanonical_manifest", "linked_root", "linked_run", "linked_manifest", "linked_map",
])
def test_exact_closed_tree_and_wire_bytes(directory, bindings, specs, unopened, fault):
    run = directory / max(specs)
    manifest = run / "run.json"
    shard = run / str(SEEDS[-1])
    if fault == "partial_root":
        directory = directory.rename(directory.with_suffix(".partial"))
    elif fault == "missing_run":
        run.rename(directory.parent / "removed")
    elif fault == "extra_run":
        (directory / ("0"*64)).mkdir()
    elif fault == "extra_file":
        (directory / "stderr").touch()
    elif fault == "renamed_run":
        run.rename(directory / ("0"*64))
    elif fault == "partial_run":
        run.rename(run.with_suffix(".partial"))
    elif fault == "extra_in_run":
        (run / "notes").touch()
    elif fault == "missing_map":
        shard.rmdir()
    elif fault == "partial_map":
        (run / f"{SEEDS[-1]}.partial").mkdir()
    elif fault == "extra_map":
        (run / str(SEEDS[-1] + 1)).mkdir()
    elif fault == "file_for_map":
        shard.rmdir()
        shard.touch()
    elif fault == "missing_manifest":
        manifest.unlink()
    elif fault == "directory_for_manifest":
        manifest.unlink()
        manifest.mkdir()
    elif fault == "noncanonical_manifest":
        manifest.write_bytes(manifest.read_bytes() + b"\n")
    else:
        path = {"linked_root": directory, "linked_run": run, "linked_manifest": manifest, "linked_map": shard}[fault]
        target = path.rename(directory.parent / "outside")
        path.symlink_to(target, target_is_directory=target.is_dir())

    with pytest.raises(ValueError):
        screen_evidence.verify(directory, **bindings)


@pytest.mark.parametrize("side", ["use", "outcome"])
def test_pair_join_rejects_detached_records_before_callback(directory, bindings, markers, monkeypatch, side):
    def detached(path, run, spec, seed):
        use, row, events = _case(next(_executors(markers))["key"], run, spec["design"], reset=False)
        key = use if side == "use" else row["key"]
        key["seat"] = False  # aliases the integer seat 0
        yield use, row, events

    monkeypatch.setattr(screen_shards, "iter_shard", detached)
    with pytest.raises(ValueError, match=f"unexpected {side}.*pair 1"):
        screen_evidence.verify(directory, **bindings, check_pair=lambda *_: pytest.fail("detached pair"))


@pytest.mark.parametrize("failure", ["raise", "false"])
def test_callback_error_stops_before_the_next_game(directory, bindings, markers, monkeypatch, failure):
    def first_only(path, run, spec, seed):
        yield _case(next(_executors(markers))["key"], run, spec["design"], reset=False)
        pytest.fail("read past a failed semantic check")

    def reject(*_):
        if failure == "false":
            return False
        raise RuntimeError("semantic failure")

    monkeypatch.setattr(screen_shards, "iter_shard", first_only)
    with pytest.raises(ValueError if failure == "false" else RuntimeError, match="semantic"):
        screen_evidence.verify(directory, **bindings, check_pair=reject)
