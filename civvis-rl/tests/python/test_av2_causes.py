"""Task 27. These tests use fabricated JSON only and never launch the simulator."""
import json
import sys
from copy import deepcopy
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.av2 import causes as c
sys.path.pop(0)


def sample():
    cov = dict(requested={"attack": 3, "move_to": 1, "end_turn": 1},
               covered={"attack": 1, "move_to": 1}, produce={}, decisions=2, turns=1,
               move_to_progress=1, capture_fallbacks=0, refusals=[])
    counts = {"requested": 5, "primary.missing": 2, "primary.advanced": 1,
              "primary.exact": 1, "primary.unlisted": 1, "flag.missing": 2, "flag.advanced": 1,
              "flag.unlisted": 1, "flag.exact": 1, "exact_applied": 1, "skipped_exact": 4,
              "effect": 1, "expansion_requests": 1, "expansion_steps": 1, "expansion_arrivals": 1,
              "pre_advance_arrivals": 1, "turns": 1, "first_turn.missing": 1,
              "first_game.missing": 1, "attack.missed": 2, "attack.missing": 2,
              "attack.unowned": 2, "post_treatment": 4, "attack.birth.buy": 3,
              "attack.miss_birth.buy": 2,
              "kind.attack.missing": 2, "kind.attack.exact": 1, "kind.end_turn.advanced": 1,
              "kind.move_to.unlisted": 1, "four_checks": 4, "flag.expansion": 1}
    return dict(coverage=cov, ttm_detail=dict(counters=counts, branching=[[2, 2]], replans=0))


def test_denominators_keep_substitutes_separate_and_count_tails():
    c.check_m(sample())


@pytest.mark.parametrize("field", [
    "requested", "primary.missing", "kind.attack.missing", "attack.missed",
    "attack.unowned", "attack.birth.buy", "attack.miss_birth.buy", "expansion_arrivals", "expansion_steps", "skipped_exact",
    "four_checks", "replans", "refusals", "move_to_progress", "effect", "primary.typo",
])
def test_bad_denominator_fails(field):
    row = sample()
    arm = row["ttm_detail"]
    if field == "replans":
        arm[field] = 1
    elif field in ("refusals", "move_to_progress"):
        row["coverage"][field] = [[1, {}]] if field == "refusals" else 0
    else:
        arm["counters"][field] = arm["counters"].get(field, 0) + 1
    with pytest.raises(ValueError):
        c.check_m(row)


def test_strict_key_join_rejects_narrowed_mixed_or_duplicate_cells():
    keys = list(c.keys())
    assert len(keys) == 200
    assert len(list(c.keys(fog_only=True))) == 100
    rows = [dict(key=k) for k in keys]
    c.check_keys(rows, keys)
    for damaged in (rows[1:], rows[::-1], rows + rows[:1], rows[:-1] + rows[:1]):
        with pytest.raises(ValueError):
            c.check_keys(damaged, keys)
    for name, value in [("seat", False), ("opp", "Random"), ("replicate", 1),
                        ("opponent_seed_salt", 1), ("max_turns", 100)]:
        copy = deepcopy(rows)
        copy[0]["key"][name] = value
        with pytest.raises(ValueError):
            c.check_keys(copy, keys)


def test_event_join_is_per_case_and_arm_and_strictly_ordered():
    key = next(c.keys())
    events = [dict(key=key, arm="M", sequence=i, schema="av2.event/1", index=None,
                   prefix_len=0, status=s, decision=i, order_offset=0, turn=1)
              for i, s in enumerate(["request", "terminal"])]
    c.check_events(key, "M", events)
    for field, bad in [("sequence", 1), ("sequence", False), ("arm", "F"),
                       ("key", dict(key, seat=1)), ("index", 0), ("status", "terminal")]:
        copy = deepcopy(events)
        copy[0][field] = bad
        with pytest.raises(ValueError):
            c.check_events(key, "M", copy)
    with pytest.raises(ValueError):
        c.check_events(key, "M", events[:1])


def test_inert_notes_and_an_unexplained_gap_have_different_dispositions():
    state = dict(game="a", log="b", log_len=1, visible="v", without_notes="v", notes="x", fog_memory="f")
    row = dict(variant="E-exact", ttm_detail=dict(counters=dict(summary_equal=1, log_equal=1)))
    terminal = dict(status="terminal", resources=[dict(field="state", before=state,
                                                        after=dict(state, notes="y", visible="new"))])
    assert c.reference_break(row, [terminal]) == ("notes_only", False)
    terminal["resources"][0]["after"]["game"] = "changed"
    assert c.reference_break(row, [terminal])[1]
    row["ttm_detail"]["counters"].update(summary_equal=0, log_equal=0)
    assert c.reference_break(row, [terminal])[1]


@pytest.mark.parametrize("content", [b'{"a":1,"a":2}\n', b'{"v":NaN}\n', b'{}', b'{}\n\n'])
def test_damaged_streams_never_pass(content, tmp_path):
    path = tmp_path / "input.jsonl"
    path.write_bytes(content)
    with pytest.raises(ValueError):
        list(c.lines(path))


def test_no_partial_report_with_absent_inputs(tmp_path):
    (tmp_path / "reference").mkdir()
    (tmp_path / "reference" / "capabilities.json").write_text(json.dumps({"variants": {}}))
    with pytest.raises((OSError, ValueError)):
        c.report(tmp_path)
    assert not (tmp_path / "causes").exists()


def test_schedule_is_three_real_resets_per_key_with_no_extra_controls():
    starts = list(c.schedule())
    assert len(starts) == 600
    for i, k in enumerate(c.keys()):
        assert starts[3*i:3*i+3] == [
            dict(seed=k["seed"], role="dev", seat=k["seat"], fog=k["fog_honest"], stage=s)
            for s in ("N", "M", "M-toggle")]


def test_reference_requires_a_matching_successful_order_prefix():
    action = dict(type="move_to", unit=7, to=[2, 3])
    prefix = dict(field="prefix", before=dict(aligned=1, next=[0, action]), after=dict(log_len=1))
    probe = dict(error=None, raw_rank=None, plus_rank=3, movement=dict(arrived=True))
    gap = dict(status="unlisted", action=action, resources=[
        prefix, dict(field="clone_apply", before=None, after=dict(real=probe, view=probe))])
    terminal = dict(status="terminal", resources=[dict(field="state", before={}, after={})])
    row = dict(variant="F-exact", key=dict(seat=0), ttm_detail=dict(counters={}))
    assert c.reference_break(row, [gap, terminal]) == ("executable_unlisted", False)
    row["variant"] = "F+-exact"
    assert c.reference_break(row, [gap, terminal])[1]
    prefix["before"]["aligned"] = 0
    assert c.reference_break(row, [gap, terminal]) == ("unknown_post_treatment", True)
    prefix["before"].update(aligned=1, next=[1, action])
    assert c.reference_break(row, [gap, terminal])[1]


def test_groups_consume_one_stream_without_reordering_or_discarding_suffixes():
    rows = [dict(key={"id": i}) for i in (1, 2)]
    events = [rows[0], rows[0], rows[1]]
    assert [len(e) for _, e in c.groups(iter(events), rows)] == [2, 1]
    for bad in (events[2:], events[::-1], events + events[:1]):
        with pytest.raises(ValueError):
            list(c.groups(iter(bad), rows))


def test_step_join_and_ancestry_reject_future_unobserved_and_inconsistent_sources():
    r = dict(step=5, root=dict(step=2), links={"birth": dict(step=4, parent=2)},
             ancestors=[dict(step=4, parent=2), dict(step=2, parent=None)], decisions=[],
             flags=["missing"], first=True, consequential=False, primary="missing", kind="attack",
             choices=[], tensor_sha256="f"*64, prior=None, local=None, prior_auto=None)
    e = dict(plan=0, order_offset=0, parent=4, decision=0, index=None, prefix_len=2,
             action=dict(type="attack"), resources=[
                 dict(field="clone_apply", before=None, after=dict(real={}, view={})),
                 dict(field="request", before=None, after=r)])
    c.request_join(e, r, c.fields(e), 2)
    for bad in (dict(ancestors=[]), dict(ancestors=[dict(step=4, parent=5)]),
                dict(links={"birth": dict(step=6)}), dict(root=dict(step=1)), dict(prior=5),
                dict(prior_auto=dict(step=8)), dict(choices=[[1, e["action"], None]], decisions=[])):
        with pytest.raises(ValueError):
            c.request_join(e, dict(r, **bad), c.fields(e), 2)


def test_frozen_comparison_includes_refused_melee_and_all_coverage_fields():
    fog = c.Counter({"attack.missed": 687, "attack.unowned": 677, "attack.absent": 686,
                     "attack.absent_unowned": 676})
    assert c.hypothesis(fog)["matches"]
    fog["attack.unowned"] -= 1
    assert not c.hypothesis(fog)["matches"]
    row = dict(native={}, ttm={}, coverage=sample()["coverage"])
    c.frozen_pair(row, deepcopy(row))
    for name in row:
        bad = deepcopy(row)
        bad[name]["changed"] = 1
        with pytest.raises(ValueError):
            c.frozen_pair(row, bad)


def test_shards_require_all_uses_sidecars_no_samples_and_a_complete_stream(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "PANEL", [100123])
    path = tmp_path / "100123"
    path.mkdir()
    keys = list(c.keys())
    rows = [dict(key=k) for k in keys]
    for name, contents in [("outcomes", rows), ("uses", keys), ("events", rows), ("samples", [])]:
        (path / (name+".jsonl")).write_bytes(b"".join(c.compact(row)+b"\n" for row in contents))

    def sign():
        (path / "sha256.json").write_bytes(c.compact({p.name:c.sha(p) for p in path.glob("*.jsonl")}))

    sign()
    assert list(c.shards(tmp_path)) == [(r, [r]) for r in rows]
    (path / "uses.jsonl").write_bytes(b"")
    with pytest.raises(ValueError):
        list(c.shards(tmp_path))
    sign()
    with pytest.raises(ValueError):
        list(c.shards(tmp_path))
    (path / "uses.jsonl").write_bytes(b"".join(c.compact(k)+b"\n" for k in keys))
    (path / "samples.jsonl").write_bytes(b"{}\n")
    sign()
    with pytest.raises(ValueError):
        list(c.shards(tmp_path))


def test_synthetic_matrix_routes_blockers_and_never_overwrites(tmp_path, monkeypatch):
    # Stub only the verified input joins. Exercise serialization and publication
    # over the full key shape without access to any game, CLI or campaign.
    root = tmp_path
    dest = root / "causes"
    (dest / ("1"*64)).mkdir(parents=True)
    (root / "protocol.json").write_bytes(c.compact(dict(initializer={"rules_fingerprint":"test"})))
    binding = {"split.json":"a"*64}
    (root / c.BINDING).write_bytes(c.compact(binding))
    frozen, refs, endpoints, rows = {}, {}, {}, []
    for key in c.keys():
        k = c.case(key)
        row = sample()
        row.update(key=key, native={}, ttm={})
        row["ttm_detail"].update(overflows=0, caps=0)
        frozen[k] = row
        endpoints[k] = {"N":{}}
        refs[k] = {v:dict(blocking=False, mechanism="identical", first=None) for v in c.VARIANTS}
        rows.append((row, []))
    refs[next(iter(refs))]["E0"].update(blocking=True, mechanism="unknown_boundary")
    monkeypatch.setattr(c, "evidence", lambda root: (binding.copy(), frozen, refs, endpoints))
    monkeypatch.setattr(c, "run_spec", lambda *a, **kw: dict(build={"rules_fingerprint":"test"}))
    monkeypatch.setattr(c, "shards", lambda path: iter(rows))
    monkeypatch.setattr(c, "common", lambda *a: {})
    monkeypatch.setattr(c, "inspect_m", lambda *a: dict(gate="unknown", **c.compare_branch({}, False)))
    result = c.report(root)
    assert result["reference_gate"] == "HOLD" and result["blockers"] == 1
    matrix = c.read(dest / "matrix.json")
    assert matrix["modes"]["fog"]["requested"] == 500
    assert matrix["chains_sha256"] == c.sha(dest / "chains.jsonl")
    c.check_keys(list(c.lines(dest / "chains.jsonl")), c.keys())
    assert "unknown_boundary" in (dest / "report.md").read_text()
    with pytest.raises(ValueError):
        c.report(root)


def test_intervention_reports_log_only_changes_and_absent_comparisons_separately():
    a = dict(game="a", log="a", log_len=1, fog_memory="f", without_notes="v")
    b = dict(a, log="other", log_len=2, notes="other")
    data = dict(state=(a, b), summary=({}, {}), next_order=({"state": a}, {"state": b}),
                next_turn=({"state": a}, {"state": b}))
    diff = c.compare_branch(data, True)
    assert diff["terminal_log_changed"] and diff["next_order_changed"]
    assert not diff["terminal_board_changed"] and not diff["next_turn_board_changed"]
    assert not diff["next_order_board_changed"] and not diff["terminal_changed"]
    b["fog_memory"] = "changed"
    assert c.compare_branch(data, True)["next_turn_board_changed"]
    assert all(v is None for v in c.compare_branch({}, False).values())
