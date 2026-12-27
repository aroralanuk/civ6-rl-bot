"""Paired reference outcomes on synthetic two-seat maps. No game starts."""
from itertools import product
import pytest
from scripts.av2 import reference_effects as effects


def panel():
    keys = [dict(study="C", seed=i, seat=seat, fog_honest=True, free_cities="Basic",
                 max_turns=250, opp="Basic", replicate=0, opponent_seed_salt=0)
            for i, seat in product((10000, 10001), range(2))]

    def record(key, v, plus, steps):
        # Supplements and expansion are perfect substitutes on map 10000.
        # The view swaps the winning seat on map 10001 with unchanged win total.
        won = (plus or steps) if key["seed"] == 10000 else key["seat"] == v
        summary = dict(winner=key["seat"] if won else None, turn=45 if won else 251,
                       verdict=0 if won else 2, score=[1, 1], cities=[1, 1], power=[5., 3.])
        return key, effects.name((v, plus, steps)), summary, str(won), str((won, v))

    return keys, [record(key, *bits) for key in keys for bits in product((0, 1), repeat=3)]


def test_substitutes_do_not_add_and_all_twelve_edges_are_paired():
    keys, rows = panel()
    report = effects.compare(keys, rows, "1" * 64)
    assert len(report["edges"]) == 12
    assert len(report["interactions"]) == 7
    assert report["interactions"]["supplements+expansion@E-exact"]["civvis"]["delta"] == -0.5
    assert report["interactions"]["supplements+expansion@E-exact"]["military"]["ci95"] == [-1., 0.]
    assert report["interactions"]["view+supplements+expansion@E-exact"]["military"]["delta"] == 0
    assert report["edges"]["E-exact->E+-exact"]["military"]["delta"] == 0.5
    same = report["edges"]["F+-exact->F+-expanded"]
    assert same["same_game"] == same["same_summary"] == same["same_log"] == 4
    assert same["civvis"]["delta"] == 0


def test_a_zero_net_change_can_hide_a_loss_gain_and_different_logs():
    keys, rows = panel()
    result = effects.compare(keys, rows, "1" * 64)
    swap = result["edges"]["E-exact->F-exact"]
    assert swap["same_log"] == 0 and swap["same_game"] == 2
    assert swap["civvis"]["delta"] == 0 and swap["civvis"]["ci95"] == [0., 0.]
    assert [swap["civvis"][k] for k in ("gained", "lost", "discordant_maps")] == [1, 1, 1]
    assert result == effects.compare(keys[::-1], rows[::-1], "1" * 64)


@pytest.mark.parametrize("bad", ["omitted", "duplicate", "E0", "seat", "mode", "winner", "unobserved"])
def test_no_selection_or_untagged_reference_rows(bad):
    keys, rows = panel()
    key, variant, summary, game, log = rows.pop()
    if bad == "duplicate":
        rows.extend([rows[0], (key, variant, summary, game, log)])
    elif bad != "omitted":
        if bad == "E0":
            variant = "E0"
        if bad == "seat":
            key = dict(key, seat=2)
        if bad == "mode":
            key = dict(key, fog_honest=False)
        if bad == "winner":
            summary = dict(summary, winner=8)
        if bad == "unobserved":
            game = None
        rows.append((key, variant, summary, game, log))
    with pytest.raises(ValueError):
        effects.compare(keys, rows, "1" * 64)


def test_zero_demand_is_distinct_from_failed_expansion():
    assert effects.movement("F+-expanded", {}) == dict(requests=0, steps=0, arrivals=0, partial=0)
    counts = {"expansion_requests": 3, "expansion_steps": 2, "partial_expansions": 1}
    record = effects.movement("F-expanded", counts)
    assert record == dict(requests=3, steps=2, arrivals=0, partial=1)


@pytest.mark.parametrize("variant,counts", [
    ("E-exact", {"expansion_requests": 1}),
    ("F-expanded", {"partial_expansions": 1}),
    ("F-expanded", {"expansion_steps": 1}),
    ("E+-expanded", {"expansion_requests": True}),
    ("E-expanded", {"expansion_requests": 2, "expansion_arrivals": 2, "expansion_steps": 1}),
])
def test_expansion_records_must_match_the_executor(variant, counts):
    with pytest.raises(ValueError):
        effects.movement(variant, counts)


def test_no_unverified_input_reaches_the_cube(tmp_path):
    folder = tmp_path / "reference"
    folder.mkdir()
    (folder / "pairs.jsonl").write_text("{}\n")
    with pytest.raises(ValueError, match="original closed"):
        effects.closed_panel(tmp_path)
