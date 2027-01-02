"""Compact public receipts only. All corruptions stay in memory."""

import json
from pathlib import Path

import pytest

from scripts.av2 import diagnosis_controls as dc


def test_closed_panel_from_another_directory(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    report = dc.verify()
    dc.main([])
    assert json.loads(capsys.readouterr().out) == report
    assert report["promotion"] == report["confirmation"] == report["acceptance"] == "HOLD"
    assert report["upstream_clearance"] == "unverified"
    assert report["pairs"] == 200 and report["historical_fog_pairs"] == 100
    assert {mode: r["cases"] for mode, r in report["modes"].items()} == {"full": 100, "fog": 100}
    fog = report["modes"]["fog"]["melee"]
    assert [fog[k] for k in ("requested", "covered", "missed", "unit_missing", "no_moves", "other")] == [
        1418, 731, 687, 677, 4, 6]
    assert (fog["absent"], fog["absent_cases"], fog["absent_maps"]) == (677, 46, 36)
    assert fog["absent_origins"] == {"faith": 618, "gold": 55, "move": 4}
    # One more projected buy collided with a live Builder.
    assert fog["absent_purchases"] == 673 and fog["purchase_linked_misses"] == 674
    full = report["modes"]["full"]["melee"]
    assert (full["requested"], full["covered"], full["missed"], full["absent"]) == (698, 414, 284, 268)
    wins = report["retention"]
    assert (wins["native_military"], wins["menu_military"], wins["retained"], wins["lost"]) == (14, 1, 0, 14)
    assert wins["replacement_keys"] == [[10020, 1]]
    assert (wins["zero_misses"], wins["no_requests"], wins["fully_covered"], wins["with_misses"]) == (8, 3, 5, 6)
    assert (wins["lost_melee_misses"], wins["lost_purchase_misses"]) == (41, 40)


@pytest.mark.parametrize("part", dc._FILES)
def test_changed_bytes_fail_before_analysis(monkeypatch, part):
    original = Path.read_bytes
    damaged = dc._ROOT / dc._FILES[part][0]
    monkeypatch.setattr(Path, "read_bytes", lambda p: b"!" if p == damaged else original(p))
    monkeypatch.setattr(dc, "_check", lambda *_: pytest.fail("untrusted evidence reached analysis"))
    with pytest.raises(ValueError, match="SHA-256"):
        dc.verify()


@pytest.fixture
def data():
    return dc._load()


@pytest.mark.parametrize("change", [
    lambda d: d["historical"].update(task24="0" * 64),
    lambda d: d["historical"]["inputs"].update({"controls/pairs.jsonl": "0" * 64}),
    lambda d: d["matrix"].update(historical_controls_sha256="0" * 64),
    lambda d: d["matrix"].update(acceptance="PASS"),
    lambda d: d["effects"]["history"].update(run_sha256="0" * 64),
    lambda d: d["cases"][0].update(mode="fog"),
    lambda d: d["cases"][0].update(covered="-1"),
    lambda d: d["historical"]["fog"][0].update(seat=False),
    lambda d: d["summary"]["modes"]["fog"]["melee"].update(absent=678),
    lambda d: d["misses"][1].update(step=d["misses"][0]["step"]),
    lambda d: d["misses"][0].update(observed_owner="0"),
    lambda d: d["misses"][0].update(origin="move"),
    lambda d: d["misses"][0].update(producer_executed="True"),
    lambda d: d["misses"][0].update(actual_debit="1"),
    lambda d: d["effects"]["history"]["groups"]["all"]["arms"]["trace"].update(military=[[10020, 0]]),
    lambda d: d["effects"]["retention"]["cases"][0].update(seat=0),
    lambda d: d["effects"]["retention"]["cases"][0].update(melee="fully_covered"),
    lambda d: d["effects"]["retention"]["groups"]["lost"]["missed_melee_by_birth"].update(buy=41),
    lambda d: d["effects"]["retention"]["groups"]["fully_covered"].update(pairs=8),
    lambda d: d["effects"]["retention"]["replacements"][0]["N"].update(verdict=0),
    lambda d: d["effects"]["retention"]["replacements"][0]["coverage"].update(attack=[40, 40]),
])
def test_reject_inconsistent_parsed_evidence(data, change):
    change(data)
    with pytest.raises(ValueError):
        dc._check(data)


def test_balanced_historical_seat_swap_still_fails(data):
    first, second = data["historical"]["fog"][:2]
    first["melee"], second["melee"] = second["melee"], first["melee"]
    with pytest.raises(ValueError, match="10000"):
        dc._check(data)
