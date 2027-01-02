"""Synthetic Task 24 contracts. No game, subprocess or external archive."""

import json
import math
import sys
import zipfile
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.av2 import baseline as b, custody

sys.path.pop(0)


def summary():
    return dict(winner=None, turn=251, verdict=2, score=[842, 738],
                cities=[3, 5], power=[379.33000000000004, 149.0])


def pair(seed=10000, seat=0, fog=True):
    return dict(seed=seed, seat=seat, fog_honest=fog, repo_commit=custody.BASE,
                civvis_commit=custody.PIN, opp="Basic", replicate=0, max_turns=250,
                build="0123456789abcdef", contract="civvis-rl/2", native=summary(), ttm=summary(),
                coverage=dict(requested={"end_turn": 250, "move": 3},
                              covered={"end_turn": 249, "move": 2}, produce={},
                              move_to_progress=0, refusals=[], decisions=251,
                              turns=250, capture_fallbacks=0))


def pairs():
    return [pair(seed, seat, fog) for seed in range(10000, 10050)
            for fog in (False, True) for seat in (0, 1)]


@pytest.mark.parametrize("bad", ["head", "pin", "gitlink", "simulator", "dirty", "simulator_dirty"])
def test_pinned_clean_source(bad):
    info = dict(head=custody.BASE, pin=custody.PIN, gitlink=custody.PIN,
                simulator=custody.PIN, dirty="", simulator_dirty="")
    b.check_source(info, custody.BASE)
    with pytest.raises(ValueError):
        b.check_source({**info, bad: "1" * 40}, custody.BASE)


def test_production_only(tmp_path):
    custody.prepare(tmp_path, fixture=True)
    before = (tmp_path / "ledger.jsonl").read_bytes()
    with pytest.raises(ValueError, match="fixture"):
        b.campaign(tmp_path)
    assert (tmp_path / "ledger.jsonl").read_bytes() == before


def test_controls_only_split_cannot_arm_baseline(tmp_path, monkeypatch):
    def unavailable(*args):
        raise OSError("no source history")

    monkeypatch.setattr(custody.legacy, "inventory", unavailable)
    document = custody.prepare(tmp_path)
    assert document["roles"]["dev"] == list(b.SEEDS)
    assert not document["roles"]["pilot"]
    with pytest.raises(ValueError, match="unregistered Task 24 allocation"):
        b.campaign(tmp_path)


def test_local_campaign_inputs_checked_before_read(tmp_path):
    (tmp_path / "ledger.jsonl").symlink_to(tmp_path / "missing")
    with pytest.raises(ValueError, match="local files"):
        b.campaign(tmp_path)


@pytest.mark.parametrize("key", ["CARGO_TARGET_DIR", "CARGO_TARGET_AARCH64_APPLE_DARWIN_RUSTFLAGS"])
def test_isolate_target_directory_but_refuse_target_flags(tmp_path, monkeypatch, key):
    monkeypatch.setattr(sys, "argv", ["baseline", "--base", "relative", "--root", str(tmp_path)])
    monkeypatch.setattr(b.os, "environ", {key: "inherited"})
    expected = "absolute BASE_RL" if key == "CARGO_TARGET_DIR" else "compiler overrides"
    with pytest.raises(ValueError, match=expected):
        b.main()


def test_optional_archive_fails_closed(tmp_path, monkeypatch):
    folder = tmp_path / "diagnosis"
    assert b.archive(folder) is None
    folder.mkdir()
    path = tmp_path / "ttm-diagnosis.zip"
    with pytest.raises(ValueError):
        b.archive(folder)
    with zipfile.ZipFile(path, "w") as z:
        for i in range(16):
            (folder / str(i)).write_bytes(b"data")
            z.writestr(f"diagnosis/{i}", b"data")
    with pytest.raises(ValueError, match="archive"):
        b.archive(folder)
    monkeypatch.setattr(b, "ARCHIVE_SHA", sha256(path.read_bytes()).hexdigest())
    assert b.archive(folder) == path.read_bytes()
    (folder / "5").write_bytes(b"changed")
    with pytest.raises(ValueError, match="member"):
        b.archive(folder)


@pytest.mark.parametrize("bad", [
    {"seed": 10050}, {"seed": 9999}, {"seat": 2}, {"seat": False}, {"fog_honest": 1},
    {"opp": "Random"}, {"replicate": 1}, {"max_turns": 100}, {"repo_commit": "1" * 40},
    {"civvis_commit": "1" * 40}, {"build": "1" * 16}, {"contract": "civvis-rl/3"},
])
def test_legacy_keys_and_build_are_closed(bad):
    rows = pairs()
    rows[-1].update(bad)
    with pytest.raises(ValueError):
        b.index_pairs(rows)


def test_require_every_mode_map_and_seat_once():
    rows = pairs()
    assert len(b.index_pairs(rows)) == 200
    for invalid in [rows[:-1], rows[1:], rows + [rows[-1]], rows[:-1] + [rows[0]]]:
        with pytest.raises(ValueError):
            b.index_pairs(invalid)


@pytest.mark.parametrize("field", ["winner", "turn", "verdict", "score", "cities", "power"])
def test_full_summary_required(field):
    rows = pairs()
    del rows[-1]["native"][field]
    with pytest.raises(ValueError):
        b.index_pairs(rows)


@pytest.mark.parametrize("bad", [
    {"turn": 250}, {"winner": 1}, {"winner": 0, "verdict": 0},
    {"winner": 1, "verdict": 1}, {"verdict": 5}, {"power": [35, 45]},
])
def test_invalid_terminal_at_teacher_seat_one(bad):
    rows = pairs()
    assert rows[-1]["seat"] == 1
    rows[-1]["native"].update(bad)
    with pytest.raises(ValueError):
        b.index_pairs(rows)


def test_no_rounding_missing_opponent_or_dropped_auto_end_tails():
    new = pair()
    changed = deepcopy(new)
    changed["ttm"]["power"][0] = math.nextafter(new["ttm"]["power"][0], math.inf)
    changed["native"]["score"][1] += 1
    changed["coverage"]["requested"]["end_turn"] -= 1
    changed["coverage"]["refusals"].append([137, {"type": "move"}])
    changed["coverage"]["capture_fallbacks"] += 1
    assert b.differences(new, deepcopy(new)) == []
    assert {d["field"] for d in b.differences(new, changed)} == {
        "ttm.power[0]", "native.score[1]", "coverage.requested.end_turn",
        "coverage.refusals", "coverage.capture_fallbacks",
    }
    bad = pairs()
    bad[-1]["native"]["cities"].pop()
    with pytest.raises(ValueError):
        b.index_pairs(bad)


def test_jsonl_rejects_truncation_and_duplicates(tmp_path):
    p = tmp_path / "rows"
    for text in [json.dumps(pair()), '{"seat":1,"seat":0}\n', '{"v":NaN}\n']:
        p.write_text(text)
        with pytest.raises(ValueError):
            b.read_rows(p)


def test_complete_matrix_and_unfiltered_control_gate():
    rows = [dict(condition=arm, seed=s, seat=i, ttm=summary())
            for arm in b.ARMS for s in range(10000, 10050) for i in range(2)]
    assert len(b.index_cases(rows)) == 1100
    for bad in [rows[1:], rows + [rows[0]], rows[:-1] + [{**rows[-1], "condition": "unknown"}]]:
        with pytest.raises(ValueError):
            b.index_cases(bad)
    u = dict(ttm=summary(), orders=5234, refused=0, skipped=0, substitutions=0)
    assert b.control_deltas(summary(), u) == []
    for key in ("skipped", "refused", "substitutions"):
        assert b.control_deltas(summary(), {**u, key: 1})
    u["ttm"]["power"][1] += 1e-10
    assert b.control_deltas(summary(), u)


def trace_fixture(monkeypatch):
    event = dict(turn=137, actual_turn=137, seed=10028, seat=1, offset=42,
                 line="T137: observed", offered=False, actual_actor_present=False,
                 request={"attack": {"unit": 130}}, actual_government="test")
    monkeypatch.setattr(b, "TRACE_SHA", sha256(b"T137: observed\n").hexdigest())
    monkeypatch.setattr(b, "TRACE_EVENTS_SHA", sha256(b.encode(event) + b"\n").hexdigest())
    return [event]


@pytest.mark.parametrize("field,wrong", [
    ("actual_turn", 138), ("actual_actor_present", True), ("offered", True),
    ("request", {"end_turn": {}}), ("offset", 41), ("actual_government", "other"),
])
def test_trace_rejects_contradictory_structure_with_identical_text(monkeypatch, field, wrong):
    events = trace_fixture(monkeypatch)
    events[0][field] = wrong
    assert b.trace_deltas({}, {}, events)
    del events[0][field]
    assert b.trace_deltas({}, {}, events)


def test_trace_observes_without_perturbation(monkeypatch):
    row = dict(condition="trace", seed=10028, seat=1, ttm=summary(),
               coverage=pair()["coverage"], hashes={"menu": "abc", "log": "123"})
    events = trace_fixture(monkeypatch)
    assert b.trace_deltas(row, deepcopy(row), events) == []
    for key in ("ttm", "coverage", "hashes"):
        assert b.trace_deltas(row, {**row, key: {}}, events)
    assert b.trace_deltas(row, row, [{**events[0], "line": "T137: changed"}])
    assert b.trace_deltas(row, row, [])
    assert b.trace_deltas(row, row, [{**events[0], "seat": 0}])


def test_preconstruct_exact_start_count_and_domain():
    starts = b.uses(range(10000, 10050), "legacy")
    assert len(starts) == 400
    assert starts[:8] == [custody.Use("dev", 10000)] * 8
    for arm in b.ARMS[1:]:
        assert len(b.uses(range(10000, 10050), arm)) == 100
    assert b.uses([10028], "turn137") == [custody.Use("dev", 10028)]
    for seeds, arm in [([10050], "control"), ([10000], "native"), ([10001], "turn137"),
                       ([10000, 10000], "trace"), ([10000], "unregistered")]:
        with pytest.raises(ValueError):
            b.uses(seeds, arm)


def test_archive_preserves_unobserved_cells_and_full_precision():
    import csv
    import io

    row = dict(seed=10000, seat=1, ttm=summary(), skipped=4, refused=2, substitutions=0)
    stream = b.historical_csv({arm: [row] for arm in b.FACTORS})
    cells = list(csv.DictReader(io.StringIO(stream.decode())))
    assert [r["alternative_site_attempts"] for r in cells] == ["", "", "", "0", "0", "0"]
    assert [r["orders_skipped_control"] for r in cells] == ["", "4", "4", "4", "4", "4"]
    assert all(r["teacher_power"] == "379.33000000000004" for r in cells)
    assert stream.count(b"\r\n") == 7


def test_captured_drift_is_keyed_by_mode_seat_and_field(monkeypatch):
    raw = pairs()
    history = b.index_pairs(raw)
    new = deepcopy(history)
    cases = {}
    for (s, i, fog), row in new.items():
        if fog:
            cases["control", s, i] = dict(ttm=deepcopy(row["native"]), skipped=0, refused=0, substitutions=0)
            cases["trace", s, i] = dict(ttm=deepcopy(row["ttm"]), coverage=deepcopy(row["coverage"]))
    new[10012, 1, False]["ttm"]["power"][0] += 1e-10
    cases["control", 10002, 0]["refused"] = 1
    cases["trace", 10001, 1]["coverage"]["requested"]["end_turn"] -= 1
    events = trace_fixture(monkeypatch)
    totals, changes = b.compare(new, history, cases, cases["trace", 10028, 1], events)
    assert totals["N=U"] == totals["M coverage"] == totals["omniscient ttm"] == 99
    assert {(c["key"], c["field"]) for c in changes} == {
        ((10002, 0, True), "refused"), ((10001, 1, True), "coverage.requested.end_turn"),
        ((10012, 1, False), "ttm.power[0]"),
    }
