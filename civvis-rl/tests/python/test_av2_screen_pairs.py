"""Synthetic Screen1 identities only. No campaign, roster or constructors."""
from itertools import chain, product

import pytest

from scripts.av2 import interventions, screen_pairs


@pytest.fixture
def starts():
    variants = interventions.contrast_plan()["variants"]
    keys = list(interventions.screen_keys(range(760100, 760112)))
    # Give the first two Random runs different treatments with identical markers.
    names = ["U", "U-site", *sorted(variants.keys() - {"U", "U-site"})]
    return [dict(run_sha256=f"{i:064x}", variant=name, key=key.copy(), arm=arm)
            for i, (opp, name) in enumerate(product(("Random", "Basic"), names), 1)
            for key in keys if key["opp"] == opp
            for arm in ("N", variants[name].get("mode", "U"))]


def _records(starts):
    uses, outcomes = [], []
    for native, other in zip(starts[::2], starts[1::2], strict=True):
        run = native["run_sha256"]
        uses.append((run, native["key"].copy()))
        row = dict(schema="av2.outcome/1", run_sha256=run, variant=other["variant"],
                   key=other["key"].copy(), executor=other["arm"], native_detail=dict(id="N"),
                   ttm_detail=dict(id=other["arm"], counters={}), coverage={})
        outcomes.append((run, row))
    return uses, outcomes


def test_complete_grid_streams_in_lockstep_with_reused_buffers(starts):
    uses, outcomes = _records(starts)
    positions = [0, 0]

    def stream(side, records):
        scratch = {}
        for run, record in records:
            positions[side] += 1
            assert abs(positions[0] - positions[1]) <= 1
            scratch.update(record)
            yield run, scratch
            scratch.clear()

    assert len(starts) == 8064
    assert screen_pairs.verify(starts, stream(0, uses), stream(1, outcomes)) == 4032
    assert positions == [4032, 4032]


def test_one_interleaved_iterator_cannot_stand_in_for_two_closed_streams(starts):
    mixed = chain.from_iterable(zip(*_records(starts), strict=True))
    with pytest.raises(ValueError):
        screen_pairs.verify(starts, mixed, mixed)


@pytest.mark.parametrize("side", [0, 1, 2], ids=["starts", "uses", "outcomes"])
@pytest.mark.parametrize("fault", ["short", "extra", "malformed"])
def test_exact_counts_and_record_shapes(starts, side, fault):
    grid = (starts, *_records(starts))
    if fault == "short":
        grid[side].pop()
    elif fault == "extra":
        grid[side].append(None)
    else:
        grid[side][0] = None
    with pytest.raises(ValueError):
        screen_pairs.verify(*grid)


@pytest.mark.parametrize("side", ["use", "outcome", "both", "all"])
@pytest.mark.parametrize("width", [1, 48], ids=["random_replicates", "whole_runs"])
def test_swaps_rejected_even_when_markers_are_identical(starts, side, width):
    uses, outcomes = _records(starts)

    def swap(rows, n):
        rows[:2*n] = rows[n:2*n] + rows[:n]

    if side == "all":
        swap(starts, 2*width)
    if side != "outcome":
        swap(uses, width)
    if side != "use":
        swap(outcomes, width)
    with pytest.raises(ValueError):
        screen_pairs.verify(starts, iter(uses), iter(outcomes))


@pytest.mark.parametrize("index,change", [
    (0, {"arm": "U"}), (1, {"arm": "N"}), (1, {"variant": "U-site"}),
    (1, {"run_sha256": f"{2:064x}"}), (0, {"extra": True}), (1, {"key": None}),
])
def test_each_projected_constructor_is_bound(starts, index, change):
    records = _records(starts)
    starts[index].update(change)
    with pytest.raises(ValueError):
        screen_pairs.verify(starts, *records)


@pytest.mark.parametrize("side", ["native", "executor", "use", "outcome", "all"])
def test_integer_alias_rejected_at_every_join(starts, side):
    uses, outcomes = _records(starts)
    keys = dict(native=starts[0]["key"], executor=starts[1]["key"], use=uses[0][1],
                outcome=outcomes[0][1]["key"])
    for name, key in keys.items():
        if side in (name, "all"):
            key["seat"] = False
    with pytest.raises(ValueError):
        screen_pairs.verify(starts, uses, outcomes)


@pytest.mark.parametrize("change", [
    {"study": "screen2"}, {"seed": 760100.0}, {"replicate": 0.0}, {"fog_honest": 1},
    {"opponent_seed_salt": 0}, {"max_turns": 250}, {"free_cities": "Random"}, {"extra": 0},
])
def test_matching_records_still_require_the_exact_case_key(starts, change):
    for start in starts[:2]:
        start["key"].update(change)
    with pytest.raises(ValueError):
        screen_pairs.verify(starts, *_records(starts))


@pytest.mark.parametrize("fault", ["run_alias", "bad_digest", "duplicate_variant", "unknown_variant",
                                   "wrong_executor", "duplicate_pair", "split_run", "missing_map"])
def test_coordinated_edits_cannot_change_the_design(starts, fault):
    if fault == "duplicate_pair":
        starts[2:4] = starts[:2]
    elif fault == "missing_map":
        for start in starts:
            if start["key"]["seed"] == 760111:
                start["key"]["seed"] = 760110
    elif fault == "wrong_executor":
        for start in starts[1:96:2]:
            start["arm"] = "L"
    else:
        change = {
            "run_alias": dict(run_sha256=starts[96]["run_sha256"]),
            "bad_digest": dict(run_sha256="0"*63),
            "duplicate_variant": dict(variant="U-site"),
            "unknown_variant": dict(variant="unknown"),
            "split_run": dict(run_sha256="0"*64),
        }[fault]
        for start in starts[:2 if fault == "split_run" else 96]:
            start.update(change)
    with pytest.raises(ValueError):
        screen_pairs.verify(starts, *_records(starts))


@pytest.mark.parametrize("side", ["use", "outcome"])
def test_outer_digest_must_match_even_for_identical_keys(starts, side):
    uses, outcomes = _records(starts)
    stream = uses if side == "use" else outcomes
    stream[0] = stream[48][0], stream[0][1]
    with pytest.raises(ValueError):
        screen_pairs.verify(starts, uses, outcomes)


@pytest.mark.parametrize("change", [
    {"schema": "av2.outcome/2"}, {"run_sha256": f"{2:064x}"}, {"variant": "U-site"},
    {"executor": "V"}, {"native_detail": {"id": "U"}}, {"ttm_detail": {"id": "N"}},
    {"native_detail": None}, {"ttm_detail": {}}, {"key": None},
])
def test_outcome_claims_and_both_arm_ids_are_bound(starts, change):
    uses, outcomes = _records(starts)
    outcomes[0][1].update(change)
    with pytest.raises(ValueError):
        screen_pairs.verify(starts, uses, outcomes)
