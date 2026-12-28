"""Synthetic native-only Screen1 histories and start markers. No campaign or games."""
import pytest

from scripts.av2 import causes, interventions, screen_control_starts, screen_panel, screen_shards
from test_av2_screen_panel import _control_bytes, _raw_control, controls, design
from test_av2_screen_starts import FIXTURES, SEEDS


pytestmark = pytest.mark.usefixtures("design")


@pytest.fixture
def keys():
    return list(interventions.screen_keys(SEEDS))


def _log(keys):
    return b"".join(b'av2_screen_controls start {"key":' + causes.compact(key) + b',"arm":"N"}\n'
                    for key in keys)


@pytest.fixture
def native(tmp_path, keys):
    path = tmp_path / "native.jsonl"
    path.write_bytes(_control_bytes(_raw_control(key) for key in keys))
    return path


def test_project_matches_both_rust_panels_in_wire_order():
    starts = screen_control_starts.project(SEEDS)
    assert len(starts) == 72
    assert all(list(start) == ["key", "arm"] and start["arm"] == "N" for start in starts)
    keys = [start["key"] for start in starts]
    assert causes.read(FIXTURES / "av2_screen1_keys.json") == {
        "Basic": causes.digest(keys[:24]), "Random": causes.digest(keys[24:])}


@pytest.mark.parametrize("seeds", [
    set(SEEDS), SEEDS[::-1], SEEDS[:-1], SEEDS + (760112,), SEEDS[:-1] + (SEEDS[-2],),
    SEEDS[:-1] + (float(SEEDS[-1]),), SEEDS[:-1] + (770000,),
])
def test_only_ordered_complete_screen1_maps(seeds):
    with pytest.raises(ValueError):
        screen_control_starts.project(seeds)


@pytest.mark.parametrize("as_text", [False, True])
def test_assignments_are_detached_from_the_verified_stream(native, keys, controls, monkeypatch, as_text):
    read = screen_shards._records
    reads = []

    def consume(path, sums):
        reads.append(path)
        for record in read(path, sums):
            yield record
            record["key"].clear()
            record["native"]["score"].clear()

    monkeypatch.setattr(screen_shards, "_records", consume)
    stderr = b"diagnostic\n" + _log(keys) + b"finished\n"
    if as_text:
        stderr = stderr.decode()
    fixed = screen_control_starts.verify(native, list(SEEDS), stderr, expected_sha256=causes.sha(native))
    assert reads == [native]
    assert fixed == list(map(tuple, controls))


@pytest.mark.parametrize("damage", [
    lambda log: log[:-1],
    lambda log: log.split(b"\n", 1)[1],
    lambda log: log + log.split(b"\n", 1)[0] + b"\n",
    lambda log: log.replace(b'"arm":"N"', b'"arm":"U"', 1),
    lambda log: log.replace(b'"seat":0', b'"seat":false', 1),
    lambda log: log.replace(b'"seat":0', b'"seat":1,"seat":0', 1),
    lambda log: log.replace(b'"arm":"N"', b'"arm": "N"', 1),
    lambda log: log.replace(b'"opponent_seed_salt":', b'"opponent_seed_salt":1', 1),
    lambda log: log + b"av2_screen1 start {}\n",
    lambda log: log + b"av2_controls start 760100 N seat=0 fog=true\n",
    lambda log: log + b"av2_other.v2: start ???\n",
    lambda log: log + b"av2_screen_controls st\n",
    lambda log: log + b'damaged {"opponent_seed_salt":0}\n',
    lambda log: log + b"\xff\n",
    lambda log: log.splitlines(),
])
def test_only_complete_canonical_native_markers(keys, damage, monkeypatch):
    def unopened(*args, **kwargs):
        pytest.fail("read native histories before checking the complete start log")

    monkeypatch.setattr(screen_panel, "read_controls", unopened)
    with pytest.raises(ValueError):
        screen_control_starts.verify("unused", SEEDS, damage(_log(keys)), expected_sha256="0"*64)


def test_swapped_random_replicates_in_either_or_both_streams(native, keys):
    ordered = _log(keys)
    keys[24], keys[25] = keys[25], keys[24]
    swapped = _log(keys)
    with pytest.raises(ValueError):
        screen_control_starts.verify(native, SEEDS, swapped, expected_sha256=causes.sha(native))

    native.write_bytes(_control_bytes(_raw_control(key) for key in keys))
    digest = causes.sha(native)
    # The general reader continues to accept any order and preserves it.
    fixed = screen_panel.read_controls(native, SEEDS, expected_sha256=digest)
    assert [key for key, *_ in fixed] == keys
    for log in (ordered, swapped):
        with pytest.raises(ValueError):
            screen_control_starts.verify(native, SEEDS, log, expected_sha256=digest)


@pytest.mark.parametrize("fault", ["missing", "extra", "duplicate", "event", "clock"])
def test_last_record_must_be_complete_valid_and_committed(native, keys, fault):
    digest = causes.sha(native)
    rows = native.read_bytes().splitlines(keepends=True)
    if fault == "missing":
        rows.pop()
    elif fault == "extra":
        rows.append(rows[-1])
    elif fault == "duplicate":
        rows[-1] = rows[0]
    else:
        final = _raw_control(keys[-1])
        if fault == "event":
            final["events"][-1]["arm"] = "U"
        else:
            final["native_detail"]["wall_ns"] += 1
        rows[-1] = _control_bytes([final])
    native.write_bytes(b"".join(rows))
    if fault != "clock":
        digest = causes.sha(native)
    with pytest.raises(ValueError):
        screen_control_starts.verify(native, SEEDS, _log(keys), expected_sha256=digest)
