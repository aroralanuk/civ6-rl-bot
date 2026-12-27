"""Cross-treatment rules for a fixed teacher batch at the first intervention."""
from copy import deepcopy
import gzip
from pathlib import Path

import pytest

from scripts.av2 import interventions, replay_variants as rv


def sample():
    requests = [dict(requested={"type": name}, reason="exact", attempts=[{"action":{"type":name}}])
                for name in ("research", "produce", "end_turn")]
    batches = [dict(before=2*i, proposal=2*i+1, requests=deepcopy(requests), after=2*i+1)
               for i in range(3)]
    trial = deepcopy(batches)
    trial[1]["requests"][1].update(reason="family", attempts=[])
    trial[1]["after"] = 20
    # A new proposal is legitimate once the earlier intervention takes effect.
    trial[2].update(before=20, proposal=21, after=21, requests=requests[1:])
    return batches, trial


def test_replan_after_first_changed_batch_is_allowed():
    control, trial = sample()
    assert rv.first_change(control, trial) == [1, 1]
    assert rv.first_change(control, control) is None


@pytest.mark.parametrize("reason", ["prefix", "before", "proposal", "suffix", "deleted", "short"])
def test_must_match_whole_proposal_before_removing_an_order(reason):
    control, trial = sample()
    if reason == "prefix":
        trial[0]["after"] = 101
    elif reason in ("before", "proposal"):
        trial[1][reason] = 100
    elif reason == "suffix":
        trial[1]["requests"][2]["requested"] = {"type":"research"}
    elif reason == "deleted":
        trial[1]["requests"].pop()
    else:
        trial.pop()
    with pytest.raises(ValueError):
        rv.first_change(control, trial)


@pytest.mark.parametrize("seat", [0, 1])
def test_control_matches_direct_native_at_every_boundary(seat):
    path = interventions.native_paths()[100123, seat]
    states = path["states"]
    observed = [deepcopy(s) for s in states]
    for s in observed[1:]:
        s["visible"] = "0"*64  # Independent notes may change the raw view.
    row = dict(initial=observed[0], ttm=deepcopy(path["summary"]),
               before_finalization=observed[6], terminal=observed[7],
               batches=[dict(before=observed[i], after=observed[i+1]) for i in range(seat,6,2)])
    rv.check_native(row, path)
    for boundary in (row["initial"], row["before_finalization"], row["terminal"],
                     *(v for b in row["batches"] for v in b.values())):
        for field in ("game", "log"):
            value = boundary[field]
            boundary[field] = "fnv1a64:aaaaaaaaaaaaaaaa"
            with pytest.raises(ValueError):
                rv.check_native(row, path)
            boundary[field] = value
    row["ttm"]["score"][0] += 1
    with pytest.raises(ValueError):
        rv.check_native(row, path)


def log():
    path = Path(__file__).parents[1] / "fixtures/av2_replay_variants.txt.gz"
    return gzip.decompress(path.read_bytes()).decode()


def test_replay_mechanics_on_both_seats():
    rows = rv.parse(log())
    result = rv.analyze(rows)
    omitted = [[r["requested"]["item"]["unit"] for batch in row["batches"]
                for r in batch["requests"] if r["reason"] == "family"]
               for row in rows if row["variant"] == "U-without-Q"]
    assert omitted == [["scout", "builder"], ["scout", "builder", "scout"]]
    assert result["cases"] == 40 and result["batches"] == 120
    assert [(r["seat"], r["variant"], r["turn"], r["offset"]) for r in result["changes"]] == [
        (0, "U-no-endpoints", 1, 2), (0, "U-without-Q", 2, 2),
        (1, "U-no-endpoints", 1, 2), (1, "U-without-Q", 1, 5)]
    for r in result["changes"]:
        assert not r["summary_changed"]
        if r["reason"] == "arrived":
            assert r["changed_terminal_fields"] == ["log"]
            assert r["attempts"] == [dict(action=dict(r["request"], type="move"), error=None)]
        else:
            assert r["reason"] == "family" and r["request"]["item"] == {"unit":"scout"}
            assert r["attempts"] == [] and r["skipped"] == 2 + r["seat"]
            assert "game" in r["changed_terminal_fields"]


@pytest.mark.parametrize("line", [0, 1, 2, -3, -2, -1])
def test_one_missing_line_is_invalid(line):
    lines = list(filter(None, log().splitlines()))
    lines.pop(line)
    with pytest.raises(ValueError):
        rv.parse("\n".join(lines))


@pytest.mark.parametrize("change", ["duplicate", "changed_origin", "plan", "position",
                                     "silent_effect", "control", "decision", "finalizer"])
def test_corrupt_real_panel(change):
    rows = rv.parse(log())
    first = next(r for r in rows if r["first_change"])
    if change == "duplicate":
        rows[1] = rows[0]
    elif change == "changed_origin":
        first["initial"]["visible"] = "0"*64
    elif change == "plan":
        rows[0]["plan_sha256"] = "1"*64
    elif change == "position":
        first["first_change"] = [0, 0]
    elif change == "silent_effect":
        next(r for r in rows[1:] if not r["first_change"])["ttm"]["score"][1] = 100
    elif change == "control":
        rows[20]["batches"][0]["after"]["game"] = rows[20]["initial"]["game"]
    elif change == "decision":
        first["batches"][0]["history"]["seat"] = True
    else:
        first["terminal"]["log_len"] += 1
    with pytest.raises(ValueError):
        rv.analyze(rows)
