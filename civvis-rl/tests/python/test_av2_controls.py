"""Control evidence checks with synthetic data. No simulator or archived run."""

import sys
from copy import deepcopy
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.av2 import controls

sys.path.pop(0)


def sample():
    key = dict(seat=1, seed=100123)
    summary = dict(turn=4, winner=None, score=[2, 1])
    counts = dict(successful_orders=5, n0_equal=1, N0_vs_N_drift_boundaries=0)
    row = dict(key=key, native=summary, ttm=summary,
               native_detail=dict(id="N", counters=counts, end_cause="turn_cap"),
               ttm_detail=dict(id="U", counters=dict(successful_orders=5), end_cause="turn_cap"))
    n = dict(game="fnv1a64:" + "a"*16, log="fnv1a64:" + "b"*16, visible="1"*64)
    u = dict(n, visible="2"*64)
    replay = dict(u, game="fnv1a64:" + "c"*16)

    def event(arm, status, left, right, *, terminal=True):
        resources = [dict(field="log_len", before=5, after=5)]
        reconstructed = status == "full_log_replay"
        if terminal and not reconstructed:
            resources.append(dict(field="summary", before=deepcopy(summary), after=deepcopy(summary)))
        return dict(key=dict(key), arm=arm, status=status, turn=4 if terminal else 1, seat=1,
                    end_cause="turn_cap" if terminal else None, before=dict(left), after=dict(right),
                    resources=resources, error=None, origin="reconstructed" if reconstructed else "observed")

    return row, [event("N", "N0=N", n, n), event("U", "N_vs_U", n, u, terminal=False),
                 event("U", "N_vs_U", n, u), event("N", "full_log_replay", n, replay),
                 event("U", "full_log_replay", u, replay)]


def test_join_preserves_separate_reconstruction_findings():
    # Raw N and U views can differ. The grouped-visibility proof is a separate check.
    controls.check_terminals(*sample())


@pytest.mark.parametrize("field", ["game", "log", "visible"])
@pytest.mark.parametrize("index", [0, 2, 3, 4])
def test_disconnected_digest_even_if_local_equality_holds(index, field):
    row, events = sample()
    for side in ("before", "after"):
        value = events[index][side][field]
        events[index][side][field] = value[:-1] + "9"
    with pytest.raises(ValueError):
        controls.check_terminals(row, events)


@pytest.mark.parametrize("index", [0, 2, 3, 4])
def test_must_have_exactly_one_terminal_per_role(index):
    row, events = sample()
    for malformed in (events + [events[index]], events[:index] + events[index+1:]):
        with pytest.raises(ValueError):
            controls.check_terminals(row, malformed)


@pytest.mark.parametrize("prop,value", [
    ("origin", "reconstructed"), ("seat", 0), ("turn", 3), ("end_cause", None),
    ("error", "failure"), ("key", {"seat": 1, "seed": 100139}),
])
def test_terminal_metadata(prop, value):
    row, events = sample()
    events[2][prop] = value
    with pytest.raises(ValueError):
        controls.check_terminals(row, events)


def test_counters_and_summaries_are_bound():
    row, events = sample()
    row["native_detail"]["counters"]["N0_vs_N_drift_boundaries"] += 1
    with pytest.raises(ValueError):
        controls.check_terminals(row, events)
    for index, wrong in [(0, 6), (1, dict(row["native"], score=[1, 2]))]:
        row, events = sample()
        events[2]["resources"][index].update(before=wrong, after=wrong)
        with pytest.raises(ValueError):
            controls.check_terminals(row, events)


@pytest.mark.parametrize("name,param", [("audit25.py", ""), ("audit_diagnosed.py", ",proof=None")])
def test_both_audits_enforce_join_before_accepting(monkeypatch, name, param):
    monkeypatch.setitem(sys.modules, "control_evidence", controls)
    body = f"def check_pair(r,events{param}):\n    return True\n"
    module = {}
    exec(controls.protect(name, body.encode()), module)
    row, events = sample()
    assert module["check_pair"](row, events)
    events[0]["after"] = events[0]["before"] = events[-1]["after"]
    with pytest.raises(ValueError, match="disconnected"):
        module["check_pair"](row, events)


@pytest.mark.parametrize("level", [1, 2])
def test_optimisation_cannot_skip_guard_or_audit(level):
    body = 'assert __debug__\nraise AssertionError("executed unchecked code")\n'
    for name in ("guard25.py", "audit25.py", "audit_diagnosed.py", "fog/build.py"):
        stub = b"def check_pair(r,events):\n    pass\n" if name == "audit25.py" else b""
        if name == "audit_diagnosed.py":
            stub = b"def check_pair(r,events,proof=None):\n    pass\n"
        source = controls.protect(name, body.encode() + stub)
        with pytest.raises(RuntimeError, match="optim"):
            exec(compile(source, name, "exec", optimize=level), {})


def test_forged_inventory_never_stages_code(tmp_path):
    (tmp_path / "SHA256SUMS").write_text("0"*64 + "  coordinator/guard25.py\n")
    with pytest.raises(ValueError, match="inventory"):
        controls.prepare(tmp_path, tmp_path / "new")
    assert not (tmp_path / "new").exists()
