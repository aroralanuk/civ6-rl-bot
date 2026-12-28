"""Invented Screen1 receipts and serial markers only. No campaign or constructors."""
from hashlib import sha256
from itertools import groupby
from weakref import ref

import pytest

from scripts.av2 import causes, interventions, replay_receipts, screen_evidence, screen_panel, screen_shards
from test_av2_screen_evidence import _executors, _write_shard, bindings, directory, unopened
from test_av2_screen_receipts import DRAFT, END, _case
from test_av2_screen_starts import SEEDS, markers, specs


@pytest.fixture
def design(monkeypatch):
    # Use the registered synthetic wire fixture without consulting any archives.
    monkeypatch.setattr(interventions, "contrast_plan", lambda: DRAFT)
    monkeypatch.setattr(replay_receipts, "_tags", lambda: {"end_turn"})


@pytest.fixture
def controls():
    # Commit to a separate set of invented native traces before opening the
    # sweep, using the wire definition independently of the receipt verifier.
    assignments = []
    for key in interventions.screen_keys(SEEDS):
        _, _, _, row, events = _case("M", key["seat"], key["opp"])
        native = [dict(e, key=key) for e in events if e["arm"] == "N"]
        stable = {k: v for k, v in row["native_detail"].items() if k not in ("cpu_ns", "wall_ns")}
        origin = sha256(causes.compact(native[0]["before"], sort=True)).hexdigest()
        path = sha256(causes.compact([row["native"], stable, native], sort=True)).hexdigest()
        assignments.append([key, origin, row["native"], path])
    return assignments


@pytest.mark.parametrize("fault", [
    "missing", "duplicate", "extra", "short", "not_record", "seat", "salt", "fog", "field",
    "winner", "score", "cities", "origin_length", "origin_type", "path_case", "path_hex", "path_type", "path_alias",
])
def test_exact_independent_controls_required_before_reading(monkeypatch, controls, bindings, fault):
    first = controls[0]
    if fault == "missing":
        controls.pop()
    elif fault == "duplicate":
        controls[-1] = first
    elif fault == "extra":
        controls.append(first)
    elif fault == "short":
        first.pop()
    elif fault == "not_record":
        controls[0] = None
    elif fault in ("seat", "salt", "fog", "field"):
        first[0].update({"seat": {"seat": False}, "salt": {"opponent_seed_salt": 0.0},
                         "fog": {"fog_honest": 1}, "field": {"extra": 0}}[fault])
    elif fault == "winner":
        first[2]["winner"] = False
    elif fault == "score":
        first[2]["score"][0] = 2.0
    elif fault == "cities":
        first[2]["cities"][0] = 2**32
    elif fault.startswith("origin"):
        first[1] = "a"*63 if fault == "origin_length" else b"a"*64
    elif fault == "path_alias":
        class Alias(str):
            def __eq__(self, other):
                return True

        first[3] = Alias("0"*64)
    else:
        first[3] = {"path_case": "A"*64, "path_hex": "z"*64, "path_type": None}[fault]

    def unopened(*args, **kwargs):
        pytest.fail("opened treatment evidence before checking the fixed assignments")

    monkeypatch.setattr(screen_evidence, "verify", unopened)
    with pytest.raises(ValueError):
        screen_panel.verify("unused", assignments=iter(controls), **bindings)


@pytest.mark.parametrize("fault", ["maps", "workers", "starts"])
def test_only_the_complete_serial_design_can_reach_a_shard(directory, bindings, specs, controls, unopened, fault):
    options = bindings.copy()
    if fault == "maps":
        options["seeds"] = SEEDS[:-1]
    elif fault == "workers":
        run, spec = next(iter(specs.items()))
        changed = dict(spec, workers=2)
        folder = (directory / run).rename(directory / causes.digest(changed))
        (folder / "run.json").write_bytes(causes.compact(changed))
    else:
        options["stderr"] = options["stderr"].rsplit(b"\n", 2)[0] + b"\n"
    with pytest.raises(ValueError):
        screen_panel.verify(directory, assignments=controls, **options)


@pytest.mark.parametrize("fault,reason", [
    ("origin", "origin"), ("native_path", "native path"), ("summary", "native summary"), ("arm", "invalid L detail"),
])
def test_first_treatment_cannot_establish_its_own_control(monkeypatch, controls, bindings, fault, reason):
    case = _case("M", 0, "Basic")
    _, _, key, row, events = case
    control = next(a for a in controls if a[0] == key)
    assert row["native"] == control[2]
    if fault == "origin":
        control[1] = "c"*64
    elif fault == "native_path":
        # Both links agree and the terminal summary and reset are untouched.
        events[0]["after"]["visible"] = events[1]["before"]["visible"] = "c"*64
    elif fault == "summary":
        control[2]["score"][0] += 1
    else:
        row["ttm_detail"]["id"] = "N"

    def first(*args, check_pair, **kwargs):
        check_pair(*case)
        pytest.fail("advanced past an unpaired or invalid treatment")

    monkeypatch.setattr(screen_evidence, "verify", first)
    with pytest.raises(ValueError, match=reason):
        screen_panel.verify("unused", assignments=controls, **bindings)


def _refused_end(row, events):
    # The replay refused the request, then ended via the separate fallback.
    batch = next(e for e in events if e["source"] == "proposal")["resources"][0]["after"]
    batch["requests"][0]["attempts"][0]["error"] = "refused"
    batch["history"]["refused"] = [END]
    batch.update(after_ai=batch["before"].copy(), fallback=True)
    row["coverage"].update(covered={}, refusals=[[1, END]])
    row["ttm_detail"]["counters"].update(ai_fallbacks=1, replay_applied=0, replay_refusals=1)


def test_disk_receipts_through_paired_reduction(directory, bindings, markers, controls):
    """Use the tracked design and action inventory through all readers, without mocks."""
    assert interventions.contrast_plan() == DRAFT
    groups = groupby(_executors(markers), lambda m: (m["run_sha256"], m["key"]["seed"]))
    for (run, seed), group in groups:
        cases = []
        for marker in group:
            key, name = marker["key"], marker["variant"]
            _, _, _, row, trace = _case(name, key["seat"], key["opp"])
            row.update(key=key, run_sha256=run)
            events = [dict(e, key=key) for e in trace]
            if name == "U-site":
                _refused_end(row, events)
            cases.append((key, row, events))
        _write_shard(directory / run / str(seed), cases)

    result = screen_panel.verify(directory, assignments=reversed(controls), **bindings)
    assert result["outcomes"] == 4032 and result["promotion"] == "HOLD"
    for opp, count in (("Basic", 24), ("Random", 48)):
        panel = result["panels"][opp]
        assert panel["pairs"] == panel["unrestricted"]["matched"] == count
        assert panel["variants"].keys() == DRAFT["variants"].keys()
        assert panel["variants"]["U-site"]["execution"]["refusals"] == count
        assert panel["variants"]["U"]["execution"]["refusals"] == 0


@pytest.mark.usefixtures("design")
@pytest.mark.parametrize("failure", [None, "final_receipt", "final_checksum"])
def test_serial_sweep_only_reduces_after_exhaustion(
        directory, bindings, markers, controls, monkeypatch, failure):
    class Events(list):
        pass

    def assigned():
        for key, origin, native, path in reversed(controls):
            yield key, origin, native, path
            key.clear()
            native["score"].clear()

    # Keep the real manifest, marker, pair, receipt and panel checks. Supply
    # one invented shard at a time, including a possible failure at final EOF.
    groups = groupby(_executors(markers), lambda m: (m["run_sha256"], m["key"]["seed"]))
    seen = 0

    def shard(path, run, spec, seed):
        nonlocal seen
        identity, group = next(groups)
        assert identity == (run, seed)
        for marker in group:
            seen += 1
            key, name = marker["key"], marker["variant"]
            _, _, _, row, trace = _case(name, key["seat"], key["opp"])
            row.update(key=key.copy(), run_sha256=run)
            row["ttm_detail"]["cpu_ns"] = 7
            events = Events(dict(e, key=key.copy()) for e in trace)
            if name == "U-site":
                _refused_end(row, events)
            if failure == "final_receipt" and seen == 4032:
                events[0]["source"] = "boundary"
            history = ref(events)
            yield key, row, events
            del events
            assert history() is None
            key.clear()
            row["ttm_detail"]["cpu_ns"] = 999
            row["ttm_detail"]["snapshots"][0]["score"].clear()
            row["native"]["power"].clear()
        if failure == "final_checksum" and seen == 4032:
            raise ValueError("bad final checksum")

    monkeypatch.setattr(screen_shards, "iter_shard", shard)
    if failure:
        def premature(*args):
            pytest.fail("reduced a sweep that failed before exhaustion")

        monkeypatch.setattr(interventions, "screen_panel", premature)
        with pytest.raises(ValueError, match="batch envelope" if failure == "final_receipt" else "final checksum"):
            screen_panel.verify(directory, assignments=assigned(), **bindings)
        assert seen == 4032
        return

    result = screen_panel.verify(directory, assignments=assigned(), **bindings)
    assert seen == 4032 and next(groups, None) is None
    assert result.keys() == {"schema", "design_sha256", "promotion", "outcomes", "panels"}
    assert result["schema"] == "task29.screen1/1" and result["design_sha256"] == DRAFT["design_sha256"]
    assert result["promotion"] == "HOLD" and result["outcomes"] == 4032
    for opp, count in (("Basic", 24), ("Random", 48)):
        panel = result["panels"][opp]
        assert panel["pairs"] == panel["unrestricted"]["matched"] == count
        assert panel["variants"].keys() == DRAFT["variants"].keys()
        assert all(v["cpu_ns"] == 7 * count for v in panel["variants"].values())
        assert panel["variants"]["U-site"]["execution"]["refusals"] == count
