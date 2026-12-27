"""Counterfactual checks on invented evidence, with zero game starts."""
from copy import deepcopy
from itertools import product

import pytest

from scripts.av2 import interventions as iv


def cube():
    # First key needs both unlock and purchase. Second loses a win on replan.
    origins = {"a": "origin-a", "b": "origin-b"}
    rows = [(key, origin, bits, int(bits[0] and bits[1]) if key == "a" else 1 - bits[2])
            for key, origin in origins.items() for bits in product((0, 1), repeat=3)]
    return origins, rows


def test_signed_differences_retaining_every_assigned_game():
    origins, rows = cube()
    result = iv.effects(origins, reversed(rows))
    assert result["100"] == [0, 0]
    assert result["010"] == [0, 0]
    assert result["001"] == [0, -1]
    assert result["110"] == [1, 0]
    assert result["111"] == [0, 0]
    assert iv.effects(origins, [(k, p, cell, 1) for k, p, cell, _ in rows]) == {
        mask: [0, 0] for mask in result
    }


def test_three_way_interaction():
    origins, rows = cube()
    result = iv.effects(origins, [(k, p, cell, int(all(cell))) for k, p, cell, _ in rows])
    assert result.pop("111") == [1, 1]
    assert len(result) == 6 and all(v == [0, 0] for v in result.values())


@pytest.mark.parametrize("fault", ["missing", "duplicate", "post_selection", "origin", "bool", "unknown"])
def test_reject_drift_or_conditioning_on_recovery(fault):
    origins, rows = cube()
    if fault == "missing":
        rows.pop()
    if fault == "duplicate":
        rows[-1] = rows[0]
    if fault == "post_selection":
        rows = [r for r in rows if r[0] != "b"]
    if fault == "origin":
        rows[-1] = ("b", "after-treatment", (1, 1, 1), 0)
    if fault == "bool":
        rows[-1] = ("b", "origin-b", (1, 1, True), 0)
    if fault == "unknown":
        rows[-1] = ("c", "origin-b", (1, 1, 1), 0)
    with pytest.raises(ValueError):
        iv.effects(origins, rows)


def test_unreachable_is_kept_and_does_not_become_a_loss():
    origins, rows = cube()
    rows[-1] = (*rows[-1][:-1], None)
    result = iv.effects(origins, rows)
    assert result["111"] == [0, None]
    assert result["001"] == [0, -1]


def panel():
    roster, rows = [], []
    for seed, seat, rep in product((111, 107, 150), range(2), range(2)):
        key = dict(seed=seed,seat=seat,replicate=rep,opp="Random",study="synthetic",free_cities="Basic",
                   max_turns=100,opponent_seed_salt=seed*4+seat*2+rep,fog_honest=True)
        origin = iv.causes.digest(["fixed", key])
        roster.append((key, origin))
        for bits in product(range(2), repeat=2):
            win = seed == 107 and all(bits)
            transfer = seed == 111 and bits[0]
            arm = dict(score=[2,3],cities=[1,1],power=[4,5],winner=seat if win or transfer else None,
                       verdict=0 if win else 4 if transfer else 2,turn=90 if win or transfer else 101)
            rows.append((key.copy(),origin,bits,arm,None))
    return roster, rows


def test_diagnostic_interactions_resample_whole_maps_and_keep_losses():
    roster, rows = panel()
    r = iv.paired_panel(roster, reversed(rows), factors=("allow","buy"),replicates=2)
    assert r == iv.paired_panel(list(reversed(roster)), rows, factors=("allow","buy"),replicates=2)
    assert r["maps"] == [107,111,150] and r["pairs"] == 12
    assert r["promotion"] == "HOLD"
    interaction = r["effects"]["11"]["military"]
    assert interaction["map_sums"] == [4,0,0]
    assert interaction["delta"] == pytest.approx(1/3)
    assert interaction["ci95"] == [0.,1.]  # A seat-level bootstrap cannot reproduce this.
    assert r["effects"]["10"]["civvis"]["delta"] == pytest.approx(1/3)
    assert r["effects"]["10"]["military"]["delta"] == 0
    assert r["cells"]["11"]["gained_civvis"] == 8
    assert r["cells"]["11"]["gained_military"] == 4
    assert r["cells"]["11"]["draws"] == 4
    assert r["cells"]["11"]["discordant_military_maps"] == 1
    assert r["effects"]["01"]["military"]["ci95"] == [0.,0.]


def test_an_unreachable_assignment_blocks_its_interaction_without_deleting_the_map():
    roster, rows = panel()
    rows[-1] = (*rows[-1][:3], None, "no reachable unit")
    r = iv.paired_panel(roster, rows, factors=("enable","buy"),replicates=2)
    assert r["pairs"] == 12 and r["cells"]["11"]["unreachable"] == 1
    assert r["effects"]["11"]["military"] == dict(delta=None, ci95=None, map_sums=[4,0,None])
    assert r["effects"]["10"]["civvis"]["delta"] == pytest.approx(1/3)
    assert r["unreachable"][0]["reason"] == "no reachable unit"


@pytest.mark.parametrize("fault", [
    "seat", "missing_map_cell", "duplicate", "boolean", "background", "salt", "fog",
    "unexplained", "nonterminal", "reason_and_result", "asymmetric", "unbalanced", "rng_reuse",
])
def test_paired_panel_refuses_misaligned_assignments(fault):
    roster, rows = panel()
    if fault == "seat":
        roster = [r for r in roster if r[0]["seat"] == 0]
        rows = [r for r in rows if r[0]["seat"] == 0]
    if fault == "missing_map_cell":
        rows = rows[:-1]
    if fault == "duplicate":
        rows[-1] = rows[0]
    if fault == "boolean":
        rows[0] = (*rows[0][:2],(False,0),*rows[0][3:])
    if fault == "background":
        rows[0] = (rows[0][0],"f"*64,*rows[0][2:])
    if fault == "salt":
        rows[-1][0]["opponent_seed_salt"] += 1
    if fault == "fog":
        for k,*_ in roster+rows:
            if k["seed"] == 111:
                k["fog_honest"] = False
    if fault == "unexplained":
        rows[-1] = (*rows[-1][:3],None,None)
    if fault == "nonterminal":
        rows[0][3]["turn"] = 89
    if fault == "reason_and_result":
        rows[0] = (*rows[0][:4],"skipped")
    if fault == "asymmetric":
        roster.pop()
        rows = rows[:-4]
    if fault == "unbalanced":
        roster = [r for r in roster if r[0]["replicate"] == 0]
        rows = [r for r in rows if r[0]["replicate"] == 0]
    if fault == "rng_reuse":
        for key,*_ in roster+rows:
            key["opponent_seed_salt"] = 0
    with pytest.raises(ValueError):
        iv.paired_panel(roster, rows, factors=("enable","buy"),replicates=2)


def test_historical_paired_report_preserves_registered_outcomes_and_retention():
    report = iv.historical()
    fog = report["modes"]["fog"]
    assert fog["pairs"] == 100 and len(fog["maps"]) == 50
    assert fog["effects"]["1"]["civvis"]["delta"] == -.17
    assert fog["effects"]["1"]["civvis"]["ci95"] == [-.24,-.10]
    assert fog["effects"]["1"]["military"]["delta"] == -.13
    assert fog["effects"]["1"]["military"]["ci95"] == pytest.approx([-.20025,-.06])
    arm = fog["cells"]["1"]
    assert (arm["retained_civvis"],arm["lost_civvis"],arm["gained_civvis"]) == (1,17,0)
    assert (arm["retained_military"],arm["lost_military"],arm["gained_military"]) == (0,14,1)
    assert arm["discordant_military_maps"] == 14 and arm["discordant_civvis_maps"] == 16


END = {"type": "end_turn"}
SCOUT = {"type": "produce", "city": 5, "item": {"unit": "scout"}}
MOVE = {"type": "move", "unit": 4, "to": [2, 10]}


def choice(i, action, source="learner_attempt", plan=1, menu=(END, MOVE, SCOUT)):
    return dict(decision=i, turn=1, plan=plan, parent=i, before={"game": i, "log": i},
                after={"game": i+1, "log": i+1}, action=action, index=menu.index(action),
                prefix_len=len(menu), refused=False, source=source,
                resources=[dict(field="offered_prefix", before=list(menu), after=None)])


def test_matching_prefix_separates_choices_from_offers():
    corrected = [choice(0, MOVE), choice(1, SCOUT, plan=2)]
    fallback = [choice(0, MOVE), choice(1, END, source="fallback")]
    same = [choice(0, MOVE), choice(1, SCOUT)]
    different = [choice(0, MOVE), choice(1, END, menu=(END, MOVE))]
    assert iv.compare(corrected, fallback, 1)["relation"] == "different_choice"
    assert iv.compare(corrected, same, 1)["relation"] == "same_choice"
    change = iv.compare(corrected, different, 1)
    assert change["relation"] == "different_menu" and not change["offered_by_control"]
    different[-1] = choice(1, SCOUT, menu=(END, SCOUT, MOVE))
    change = iv.compare(corrected, different, 1)
    assert change["relation"] == "different_menu" and change["offered_by_control"]


@pytest.mark.parametrize("fault", ["state", "choice", "previous_offer", "refused", "early_end"])
def test_no_attribution_from_an_unmatched_history(fault):
    a = [choice(0, MOVE), choice(1, SCOUT, plan=2)]
    b = deepcopy(a)
    if fault == "state":
        b[1]["before"]["game"] += 1
    if fault == "choice":
        b[0] = choice(0, END)
    if fault == "previous_offer":
        b[0] = choice(0, MOVE, menu=(END, MOVE))
    if fault == "refused":
        b[0]["refused"] = True
    if fault == "early_end":
        b.pop()
    assert iv.compare(a, b, 1)["relation"] == "unmatched"


@pytest.mark.parametrize("fault", ["duplicate", "missing", "truncated", "bad_index", "wrong_action",
                                   "menu_after", "bool", "automatic"])
def test_reject_inconsistent_menu(fault):
    e = choice(0, MOVE)
    if fault == "duplicate":
        e["resources"] *= 2
    if fault == "missing":
        e["resources"].clear()
    if fault == "truncated":
        e["resources"][0]["before"].pop()
    if fault == "bad_index":
        e["index"] = -1
    if fault == "wrong_action":
        e["action"] = SCOUT
    if fault == "menu_after":
        e["resources"][0]["after"] = []
    if fault == "bool":
        e["index"] = True
    if fault == "automatic":
        e["index"] = None
    with pytest.raises(ValueError):
        iv.menu(e)


def simulated():
    actions = [choice(0, MOVE), choice(1, SCOUT, plan=2)]
    for a in actions:
        a["parent"] = 0
    report = dict(plans=2, recovered=1,
                  ledger=[dict(action=MOVE, plan=1, offset=0, status="exact"),
                          dict(action=END, plan=1, offset=1, status="cancelled"),
                          dict(action=SCOUT, plan=2, offset=0, status="exact")])
    return (actions, {1: report})


def test_proposals_retained_even_when_offers_are_identical():
    case = simulated()
    earlier = deepcopy(case)
    earlier[1][1]["ledger"][-1].update(action=END)
    earlier[0][1] = choice(1, END, plan=2)
    earlier[0][1]["parent"] = 0
    [item] = iv.frames(case, {"zero": earlier, "legacy": case})
    assert item["recovered"] and item["proposal"][0]["action"] == SCOUT
    assert item["zero"]["relation"] == "different_choice"
    assert item["zero"]["proposal"][0]["action"] == END
    assert item["legacy"]["relation"] == "same_choice"


def test_unrecovered_plan_without_a_submit_remains_in_denominator():
    actions, reports = simulated()
    actions.pop()
    reports[1]["ledger"][-1]["status"] = "unoffered"
    reports[1]["recovered"] = 0
    [item] = iv.frames((actions, reports), {"legacy": simulated()})
    assert not item["recovered"] and item["legacy"]["relation"] == "no_selection"


def test_fallback_does_not_count_as_a_recovered_action():
    actions, reports = simulated()
    actions[-1] = choice(1, END, source="fallback", plan=2)
    reports[1]["ledger"][-1]["status"] = "unoffered"
    reports[1]["recovered"] = 0
    [item] = iv.frames((actions, reports), {"legacy": simulated()})
    assert not item["recovered"] and item["selection"]["source"] == "fallback"


def test_overclaimed_recovery_rejected():
    actions, reports = simulated()
    reports[1]["recovered"] += 1
    with pytest.raises(ValueError):
        iv.frames((actions, reports), {"legacy": simulated()})


def test_incomplete_case_grid_and_version_fail_closed():
    with pytest.raises(ValueError, match="grid"):
        iv.diagnose({})
    with pytest.raises(ValueError, match="diagnostic"):
        iv.verify_design({"settings": {"executor_diagnostics": 2}})


def completed_turn():
    key = {"seed": 100123, "seat": 1}
    state = {"game": "final", "log": "final", "visible": "final"}
    row = dict(key=key, executor="R", coverage=dict(decisions=0, turns=1), ttm_detail=dict(replans=0))
    end = dict(key=key, arm="R", schema="av2.event/1", sequence=0, decision=0, order_offset=0,
               turn=2, prefix_len=0, index=None, action=None, status="terminal", resources=[],
               before=state, after=state, end_cause="turn_cap")
    report = dict(turn=1, plans=1, ledger=[], recovered=0)
    last = dict(end, status="teacher_turn", sequence=1, turn=1, end_cause=None,
                resources=[dict(field="executor", before=None, after=report)])
    return dict(row=row, events=[end,last])


def test_executor_emits_one_final_accounting_record_after_advance():
    case = completed_turn()
    assert iv.transcript(case) == ([], {1: dict(turn=1, plans=1, ledger=[], recovered=0)})
    # Reference and attribution streams still terminate at the final observation.
    with pytest.raises(ValueError, match="terminal"):
        iv.causes.check_events(case["row"]["key"], "R", case["events"])


@pytest.mark.parametrize("field,value", [
    ("after", {}), ("before", {}), ("decision", 2), ("end_cause", "turn_cap"),
    ("sequence", 0), ("action", MOVE), ("status", "applied"), ("index", 0),
])
def test_final_accounting_record_cannot_resume_play(field, value):
    case = completed_turn()
    case["events"][-1][field] = value
    with pytest.raises(ValueError):
        iv.transcript(case)


def test_guard_binds_menu_order_and_even_unselected_actions():
    data = dict(events=[choice(0, MOVE)], row=dict(wall_ns=37))
    clone = deepcopy(data)
    clone["row"]["wall_ns"] = 40
    assert iv.fingerprint([clone]) == iv.fingerprint([data])
    clone["events"][0]["resources"][0]["before"] = [SCOUT, MOVE, END]
    assert iv.fingerprint([clone]) != iv.fingerprint([data])


def operator_receipt():
    return dict(confirmation="HOLD", resume_starts=0, ledger="a"*64,
                release=dict(profile="release", clean=True, submodule_clean=True,
                             civvis_commit=iv.causes.PIN, features=iv.causes.FEATURES),
                report=dict(profile="release", role="engineering", cases=36, observed_starts=72,
                            matched_controls_26=18, matched_e0=9, events=890))


@pytest.mark.parametrize("section,field,value", [
    ("release", "profile", "debug"), ("release", "clean", False), ("release", "features", []),
    ("release", "submodule_clean", 1), ("report", "role", "dev"), ("report", "cases", 35),
    ("report", "matched_controls_26", 17), ("report", "matched_e0", 8),
    ("report", "observed_starts", 71), ("report", "events", 889),
    (None, "confirmation", "OPEN"), (None, "resume_starts", False), (None, "ledger", "b"*64),
])
def test_audit_must_cover_the_release_ledger_and_whole_grid(section, field, value):
    audit = operator_receipt()
    iv.check_receipt(audit, "a"*64, 890)
    (audit[section] if section else audit)[field] = value
    with pytest.raises(ValueError):
        iv.check_receipt(audit, "a"*64, 890)


def test_find_late_split_inside_matched_replans():
    actual, reports = simulated()
    other = deepcopy((actual, reports))
    other[0].append(choice(2, END, plan=2))
    actual.append(choice(2, MOVE, plan=2))
    result = iv.first_split((actual, reports), other)
    assert result["decision"] == 2 and result["relation"] == "different_choice"
    assert result["left"]["action"] == MOVE and result["right"]["action"] == END
    assert result["left"]["menu"] == result["right"]["menu"]
    assert iv.first_split(other, other) == {"relation": "matched_choices", "decisions": 3}


def test_do_not_skip_an_automatic_transition_or_a_different_outcome():
    actual, reports = simulated()
    other = deepcopy((actual, reports))
    other[0][0]["after"]["game"] = 100
    change = iv.first_split((actual, reports), other)
    assert change["decision"] == 0 and change["relation"] == "different_result"
    other[0][0]["after"]["game"] = 1
    other[0][0]["automatic_before"] = [{"action": END}]
    assert iv.first_split((actual, reports), other)["relation"] == "unmatched"
    assert iv.compare(actual, other[0], 1)["relation"] == "unmatched"


def design():
    return dict(study="engineering", arms=["N", "V"], executor="V", variant="M-V-2-checkpoint",
                config=dict(k_max=512, max_turns=3),
                settings=dict(executor_diagnostics=3, teacher=dict(mode="V", extra=2, fresh_per_turn=False)))


@pytest.mark.parametrize("field,value", [("mode", "R"), ("extra", 0), ("fresh_per_turn", True)])
def test_controls_require_the_declared_budget_and_memory(field, value):
    d = design()
    iv.verify_design(d)
    d["settings"]["teacher"][field] = value
    with pytest.raises(ValueError):
        iv.verify_design(d)


def test_step_one_plan_never_needs_a_roster_or_counts_starts():
    result = iv.contrast_plan()
    assert result["promotion"] == "HOLD" and result["study"] == "screen1"
    assert result["pairs_per_variant"] == 72
    assert result["outcomes"] == 72 * len(result["variants"])
    assert not {"seeds", "starts", "reservations"} & result.keys()
    assert len(result["design_sha256"]) == 64
    assert result == iv.contrast_plan()
    emitted = iv.causes.decode(iv.causes.compact(result, sort=True))
    assert emitted.pop("design_sha256") == iv.causes.digest(emitted)
    assert {v["profile"] for v in result["variants"].values()} == {"U", "M", "F"}
    assert len(set(map(iv.causes.digest, result["variants"].values()))) == len(result["variants"])
    for edge in result["edges"]:
        a, b = (result["variants"][edge[k]] for k in ("control", "variant"))
        assert {k for k in a | b if not iv.same(a[k], b[k])} == {edge["factor"]}
        assert edge["factor"] != "profile"


def test_replay_deletions_protect_tactical_choices_and_separate_districts():
    variants = iv.contrast_plan()["variants"]
    assert variants["U"]["skip"] == []
    assert variants["U-without-P"]["skip"] == ["buy", "buy_building", "buy_district"]
    assert variants["U-without-unit-building"]["skip"] == ["buy", "buy_building"]
    assert variants["U-without-Q"]["skip"] == ["produce"]
    assert variants["U-no-endpoints"]["move_to"] == "offered_steps"
    assert variants["U-no-endpoints"]["skip"] == []
    for vid, v in variants.items():
        if v["profile"] == "U":
            assert not set(v["skip"]) & {"move", "move_to", "declare_war", "keep_city", "raze_city",
                                        "end_turn", "attack", "city_strike"}
            assert v["retain_tail"] is True
    assert variants["U-item"]["membership"] == "item"
    assert variants["U-site"]["membership"] == "exact"
    assert variants["U-site"]["queue"] is False
    assert variants["U-queue"]["membership"] == "unrestricted"
    assert variants["U-exact-queue"]["membership"] == "exact"
    assert variants["U-exact-queue"]["queue"] is True


@pytest.mark.parametrize("profile", ["M","F"])
def test_uncapped_and_menu_controls_do_not_change_planner_memory(profile):
    result = iv.contrast_plan()
    variants = result["variants"]
    base = variants[profile]
    assert (base["cap"],base["k"]) == ((64,512) if profile == "M" else (None,None))
    assert base["mask_refused"] and base["mode"] == "L"
    arms = [v for v in variants.values() if v["profile"] == profile]
    assert {v["cap"] for v in arms} == {64,128,None}
    assert {v["k"] for v in arms} == {512,1024,None}
    for flag in ["mask_refused", "automation", "auto_single"]:
        assert {v[flag] for v in arms} == {False,True}
    for v in arms:
        if v["extra"] > 0:
            zero = dict(v,extra=0)
            assert zero in arms
            assert any(variants[e["control"]] == zero and variants[e["variant"]] == v
                       for e in result["edges"] if e["factor"] == "extra")
        if v["mode"] != "L":
            assert dict(v,mode="L",extra=0,fresh_per_turn=False) == base


@pytest.mark.parametrize("fault", ["panel","pin","inventory","no_group","fixed","step","hidden_k","duplicate",
                                    "no_zero","c10","fresh","post_selection"])
def test_contrast_design_rejects_omissions_and_scope_creep(fault):
    design = iv.causes.read(iv.CONTRASTS)
    if fault == "panel":
        design["panels"][1]["replicates"] = 1
    if fault == "pin":
        design["civvis"] = "f"*40
    if fault == "inventory":
        design["inventory_sha256"] = "0"*64
    if fault == "no_group":
        design["remove"].remove("T")
    if fault == "fixed":
        design["remove"].append("fixed_tactical")
    if fault == "step":
        design["remove"].append("Mv")
    if fault == "hidden_k":
        design["menus"]["F"]["k"] = 512
    if fault == "duplicate":
        design["levels"]["cap"].append(64)
    if fault == "no_zero":
        design["planners"]["fresh"].remove(0)
    if fault == "c10":
        design["menus"]["M"]["mask_refused"] = False
    if fault == "fresh":
        design["planners"]["fresh"].append(3)
    if fault == "post_selection":
        design["recovered_only"] = True
    with pytest.raises(ValueError):
        iv.contrast_plan(design)


def historical_control():
    key = next(iv.causes.keys(fog_only=True))
    summary = dict(cities=[3,2], score=[401,230], power=[204.0,150.0], winner=None, turn=251, verdict=2)
    coverage = dict(requested=dict(attack=5, move=1), covered=dict(attack=2, move=1))
    pair = dict(native=summary, ttm=summary, coverage=coverage)
    replay = dict(ttm=summary, hashes=dict(gameplay=11, log=23), skipped=0, refused=0, substitutions=0, orders=8)
    menu = dict(ttm=summary, hashes=dict(gameplay=15, log=26), coverage=coverage,
                diagnostic=dict(why={"attack:unit_missing": 2, "attack:no_moves": 1}))
    counters = dict(replay_requested=8, replay_applied=8, replay_skips=0, replay_refusals=0)
    control = dict(key=key, ttm=summary, native=summary, ttm_detail=dict(counters=counters))
    terminal = dict(game="fnv1a64:000000000000000b",log="fnv1a64:0000000000000017",visible="n/a")
    return (key, pair, replay, menu, control, terminal)


def test_baseline_reconciliation_records_actual_actor_disposition_and_terminal_hashes():
    row = iv.control_case(*historical_control())
    assert (row["seed"],row["seat"]) == (10000,0)
    assert row["orders"] == 8
    assert row["melee"] == dict(requested=5, covered=2, missed=3, unit_missing=2, no_moves=1, other=0)
    assert row["M"] == dict(game="fnv1a64:000000000000000f",log="fnv1a64:000000000000001a")
    assert row["U"] == dict(game="fnv1a64:000000000000000b",log="fnv1a64:0000000000000017")


@pytest.mark.parametrize("fault", ["seat", "menu", "coverage", "order", "drift", "refused", "applied",
                                    "game", "log", "bool", "refusal", "overflow", "unbalanced", "wrong_kind"])
def test_refuse_inconsistent_replay_evidence(fault):
    key, pair, replay, menu, control, terminal = historical_control()
    if fault == "seat":
        control["key"] = dict(key,seat=1)
    if fault == "menu":
        menu["ttm"] = dict(menu["ttm"],power=[204.000000001,150.0])
    if fault == "coverage":
        menu["coverage"] = dict(menu["coverage"], covered={"attack":1})
    if fault == "order":
        replay["orders"] += 1
    if fault == "drift":
        control["ttm"] = dict(control["ttm"],score=[402,230])
    if fault == "refused":
        replay["refused"] += 1
    if fault == "applied":
        control["ttm_detail"]["counters"]["replay_applied"] = 7
    if fault in ("game", "log"):
        terminal[fault] = "fnv1a64:0000000000000000"
    if fault == "bool":
        menu["diagnostic"]["why"]["attack:no_moves"] = True
    if fault in ("refusal","overflow"):
        menu["diagnostic"]["why"]["attack:"+fault] = 1
    if fault == "unbalanced":
        menu["diagnostic"]["why"]["attack:unit_missing"] -= 1
    if fault == "wrong_kind":
        menu["diagnostic"]["why"]["move:other"] = 1
    with pytest.raises(ValueError):
        iv.control_case(key,pair,replay,menu,control,terminal)


def test_prior_end_and_past_k_are_not_actor_misses():
    args = historical_control()
    args[3]["diagnostic"]["why"] = {"attack:ended": 1, "attack:past_k": 1, "attack:refused": 1}
    melee = iv.control_case(*args)["melee"]
    assert melee["unit_missing"] == 0 and melee["missed"] == 3
    assert melee["ended"] == melee["past_k"] == melee["refused"] == 1


def screen_detail(arm, limit, name):
    turns = min(limit, arm["turn"])
    capped = arm["turn"] > limit
    end = dict(alive=[True,True], growth=[3,5], spend=[9000,4000])
    snapshots = [dict(horizon=h, terminal=h >= turns, at_risk=h <= turns, **end,
                      score=arm["score"], cities=arm["cities"], power=arm["power"])
                 for h in (25,50,100,150,250)]
    return dict(id=name, turns=turns, snapshots=snapshots, **end,
                end_cause="turn_cap" if capped else "finished",
                victory_type="draw" if capped else "domination",
                military_provenance="{}", counters={}, branching=[],
                caps=0, replans=0, overflows=0, cpu_ns=7, wall_ns=50)


def screen_fixture():
    # Fabricated keys within the screen domain, no split or constructor.
    design = iv.contrast_plan()
    maps = tuple(range(760100,760112))
    roster, rows = [], []
    for seed, seat, opp in product(maps, range(2), ("Basic","Random")):
        for rep in range(1 + (opp == "Random")):
            salt = (0xB1 << 56 | seed << 8 | seat << 4 | rep) ^ seed ^ (1-seat) if opp == "Random" else 0
            key = dict(study="screen1",seed=seed,seat=seat,opp=opp,free_cities="Basic",fog_honest=True,
                       max_turns=250 if opp == "Basic" else 100,replicate=rep,opponent_seed_salt=salt)
            before = iv.causes.digest(["initial",key])
            draw = dict(score=[30,40],cities=[1,2],power=[10,9],winner=None,verdict=2,turn=key["max_turns"]+1)
            win = dict(draw, winner=seat, verdict=0, turn=50)
            roster.append((key,before,draw))
            native_detail = screen_detail(draw, key["max_turns"], "N")
            native_detail["counters"] = dict(teacher_probe_uses_player_observation=1,
                                              ai_turns=5, ai_fallbacks=0, successful_orders=6,
                                              teacher_gold_milli=9000, teacher_faith_milli=0,
                                              opponent_gold_milli=4000, opponent_faith_milli=0)
            for variant, settings in design["variants"].items():
                arm = win if variant == "U-exact-queue" and seed == maps[0] else draw
                if variant == "M" and opp == "Basic" and seat == 1:
                    arm = dict(draw,winner=0,verdict=1,turn=96)
                executor = settings.get("mode","U")
                detail = screen_detail(arm, key["max_turns"], executor)
                detail.update(cpu_ns=0 if variant == "M" else 7)
                if executor != "U":
                    k = settings["k"]
                    detail.update(branching=[[4,2],[k or 1300,2]], overflows=2 if k else 0)
                    labels = "labels_checked" if settings["profile"] == "M" else "unencoded_choices"
                    detail["counters"] = {labels:4, "original_requests":5, "plans":2, "turns_with_1_plans":2}
                coverage = dict(decisions=4, turns=2, requested={"move":4,"buy":1}, covered={"move":4},
                                refusals=[], capture_fallbacks=0, move_to_progress=0, produce={})
                if variant == "U":
                    coverage.update(requested={"move":4})
                    detail["counters"] = dict(native_detail["counters"], replay_requested=4, replay_applied=4,
                                               replay_refusals=0, replay_skips=0,
                                               teacher_uses_player_observation=1)
                row = dict(schema="av2.outcome/1",key=key,variant=variant,executor=executor,
                           native=draw,native_detail=dict(native_detail, wall_ns=len(rows)+1),
                           ttm=arm,ttm_detail=detail,coverage=coverage)
                rows.append((design["design_sha256"],settings,before,row))
    return maps, roster, rows


def test_screen_is_fully_assigned_paired_and_opponent_stratified():
    maps, roster, rows = screen_fixture()
    keys = list(iv.screen_keys(maps))
    # Compare Rust's ordered wire records, including replicate and C5 salt.
    hashes = iv.causes.read(iv.causes.ROOT/"tools/ttm/tests/fixtures/av2_screen1_keys.json")
    assert hashes == {opp:iv.causes.digest([key for key in keys if key["opp"] == opp])
                      for opp in ("Basic","Random")}
    assert len(keys) == len(roster) == 72
    assert {iv.causes.compact(k,sort=True) for k in keys} == {
        iv.causes.compact(k,sort=True) for k,_,_ in roster}
    assert len({(k["seed"] ^ (1-k["seat"]) ^ k["opponent_seed_salt"]) for k in keys if k["opp"]=="Random"}) == 48
    result = iv.screen_panel(maps, reversed(roster), reversed(rows))
    assert result["promotion"] == "HOLD" and result["outcomes"] == 4032
    for opp, width in (("Basic",2),("Random",4)):
        part = result["panels"][opp]
        assert len(part["edges"]) == 69 and len(part["variants"]) == 56
        assert part["pairs"] == 12*width
        assert part["unrestricted"] == dict(cases=12*width, orders=48*width,
                                             matched=12*width, discrepancies=[])
        interaction = part["production"]["effects"]["11"]["military"]
        assert interaction["map_sums"] == [width]+[0]*11
        assert interaction["delta"] == pytest.approx(1/12)
        edge = next(e for e in part["edges"] if e["control"]=="U-queue" and e["variant"]=="U-exact-queue")
        assert edge["effects"]["military"] == interaction
        assert edge["paired"]["retained_civvis"] == 0 and edge["paired"]["gained_civvis"] == width
        m = part["variants"]["M"]
        assert m["paired"]["military_losses"] == (12 if opp=="Basic" else 0)
        assert m["cpu_ns"] is None and part["variants"]["U"]["cpu_ns"] == 7*12*width
        assert m["decisions"] == 4*12*width and m["overflows"] == 2*12*width
        assert m["execution"]["requested"] == 5*12*width
        assert m["execution"]["misses"] == {"buy":12*width}
        assert m["execution"]["decisions_per_teacher_turn"] == 2
        assert m["execution"]["decisions_per_episode"] == 4
        assert m["execution"]["offered_p95"] == 512
        assert m["execution"]["labels_checked"] == m["decisions"]
        assert m["execution"]["decision_unit"] == "offered_index"
        assert part["variants"]["F"]["execution"]["unencoded_choices"] == 4*12*width
        assert part["variants"]["F"]["execution"]["offered_p95"] == 1300
        assert part["variants"]["U"]["execution"]["offered_p95"] is None
        assert part["variants"]["U"]["execution"]["labels_checked"] == 0
        assert part["variants"]["U"]["execution"]["decision_unit"] == "replay_order"


def test_request_coverage_can_differ_from_the_number_of_indexed_choices():
    _, _, rows = screen_fixture()
    _, settings, _, row = next(r for r in rows if r[3]["variant"] == "M-V-1-checkpoint")
    d, v = row["ttm_detail"], row["coverage"]
    d.update(replans=1, caps=1)
    d["counters"].update(plans=3, turns_with_1_plans=1, turns_with_2_plans=1,
                         original_requests=4, replan_requests=1, replan_decisions=2,
                         recovered=1, ambiguous_menus=1)
    v.update(covered={"move":3}, refusals=[[1, {"type":"move"}]])
    result = iv.execution.summarize([row], settings)
    assert (result["requested"], result["decisions"], result["covered"]) == (5,4,3)
    assert result["misses"] == {"buy":1, "move":1}
    assert (result["recovered"], result["replan_decisions"]) == (1,2)
    assert result["refusal_rate"] == .25
    assert result["ambiguous_menus"] == 1 and not result["ambiguous_labels"]


def test_automated_only_episode_has_no_choice_rate_or_branching_denominator():
    _, _, rows = screen_fixture()
    _, settings, _, row = next(r for r in rows if r[3]["variant"] == "M")
    row["ttm_detail"].update(branching=[], counters={}, overflows=0)
    row["coverage"].update(requested={}, covered={}, turns=0, decisions=0)
    result = iv.execution.summarize([row], settings)
    assert result["episodes"] == 1 and result["decisions_per_episode"] == 0
    assert all(result[k] is None for k in
               ("decisions_per_teacher_turn","refusal_rate","offered_max","offered_p95"))


@pytest.mark.parametrize("fault", [
    "underflow", "unrequested", "unknown_width", "duplicate_width", "too_wide", "too_many_overflows",
    "uncapped", "unsliced", "refused", "teacher_budget", "no_recovery", "rolled", "wrong_labels",
    "ambiguous", "mislabeled", "replan_attempts", "incomplete", "unrestricted",
])
def test_execution_does_not_confuse_coverage_sampling_and_planner_retries(fault):
    _, _, rows = screen_fixture()
    name = {"uncapped":"F", "unsliced":"F", "mislabeled":"F", "unrestricted":"U"}.get(fault,"M")
    _, settings, _, row = next(r for r in rows if r[3]["variant"] == name)
    d = row["ttm_detail"]
    v = row["coverage"]
    c = d["counters"]
    iv.execution.summarize([row],settings)
    if fault == "underflow":
        v["covered"]["move"] = 5
    if fault == "unrequested":
        v["covered"]["attack"] = 1
    if fault == "unknown_width":
        d["branching"] = [[4,3]]
    if fault == "duplicate_width":
        d["branching"] = [[512,2],[512,2]]
    if fault == "too_wide":
        d["branching"][-1][0] = 513
    if fault == "too_many_overflows":
        d["overflows"] = 3
    if fault == "uncapped":
        d["caps"] = 1
    if fault == "unsliced":
        d["overflows"] = 1
    if fault == "refused":
        v["refusals"] = [[1,{"type":"move"}]] * 5
    if fault == "teacher_budget":
        d["replans"] = 1
        c["plans"] += 1
    if fault == "no_recovery":
        c["recovered"] = 1
    if fault == "rolled":
        c["plans"] += 1
    if fault == "wrong_labels":
        c["labels_checked"] = 3
    if fault == "ambiguous":
        c["ambiguous_labels"] = 1
    if fault == "mislabeled":
        c.update(labels_checked=4,unencoded_choices=0)
    if fault == "replan_attempts":
        c["replan_decisions"] = 1
    if fault == "incomplete":
        c["original_requests"] -= 1
    if fault == "unrestricted":
        d["branching"] = [[4,4]]
    with pytest.raises(ValueError):
        iv.execution.summarize([row],settings)


@pytest.mark.parametrize("fault", ["no_key","duplicate_key","missing","duplicate","collapsed_map","duplicate_seed",
                                   "salt","seat","horizon","origin","native","treatment","design","off_support",
                                   "cost","executor","fog","variant","scope","stale",
                                   "native_path","missing_native","arm_id"])
def test_screen_refuses_partial_or_unpaired_evidence(fault):
    maps, roster, rows = screen_fixture()
    sha, settings, origin, row = rows[0]
    if fault == "no_key":
        roster.pop()
    if fault == "duplicate_key":
        roster[0] = roster[1]
    if fault == "missing":
        rows.pop()
    if fault == "duplicate":
        rows[0] = rows[1]
    if fault == "collapsed_map":
        maps = maps[:-1]
        roster = [r for r in roster if r[0]["seed"] in maps]
        rows = [r for r in rows if r[3]["key"]["seed"] in maps]
    if fault == "duplicate_seed":
        maps = (*maps[:-1],maps[0])
    if fault == "salt":
        # Even a change in both the supplied assignment and every observed arm must fail.
        roster[1][0]["opponent_seed_salt"] ^= 0xFF
    if fault == "seat":
        row["key"] = dict(row["key"],seat=False)
    if fault == "horizon":
        row["key"]["max_turns"] = 100
    if fault == "origin":
        rows[0] = sha, settings, "2"*64, row
    if fault == "native":
        row["native"] = dict(row["native"],power=[11,9])
    if fault == "native_path":
        row["native_detail"] = deepcopy(row["native_detail"])
        row["native_detail"]["snapshots"][0]["power"] = [11,9]
    if fault == "missing_native":
        del row["native_detail"]
    if fault == "arm_id":
        row["ttm_detail"]["id"] = "N"
    if fault == "treatment":
        rows[0] = sha, dict(settings,queue=True), origin, row
    if fault == "design":
        rows[0] = "0"*64, settings, origin, row
    if fault == "off_support":
        row["ttm"] = None
    if fault == "cost":
        row["ttm_detail"]["cpu_ns"] = False
    if fault == "executor":
        row["executor"] = "R"
    if fault == "fog":
        row["key"]["fog_honest"] = False
    if fault == "variant":
        row["variant"] = "U-unknown"
    if fault == "scope":
        row["key"]["study"] = "screen2"
    if fault == "stale":
        row["schema"] = "av2.outcome/0"
    with pytest.raises(ValueError):
        iv.screen_panel(maps,roster,rows)


def test_rust_screen_template_fixture_is_the_complete_current_draft():
    path = iv.causes.ROOT/"tools/ttm/tests/fixtures/av2_screen1.json"
    assert path.read_bytes() == (iv.json.dumps(iv.contrast_plan(),sort_keys=True,allow_nan=False)+"\n").encode()
    assert iv.causes.sha(path) == "9f895f0a2f3e03bf1f0a933da981ecb1ad6e7bb967356787d2ef0c3ae87cb0cf"


def continuation(turns):
    actions, reports = [], {}
    for turn in range(1,turns+1):
        _, local = simulated()
        reports[turn] = local[1]
        for plan, action in ((1,MOVE),(2,SCOUT)):
            actions.append(dict(choice(len(actions),action,plan=plan),turn=turn))
    return actions, reports


@pytest.mark.parametrize("operation", ["split","frames"])
def test_long_continuation_checks_each_offer_a_bounded_number_of_times(operation,monkeypatch):
    actual = continuation(24)
    peer = deepcopy(actual)
    calls = 0
    read = iv.menu
    def counted(event):
        nonlocal calls
        calls += 1
        return read(event)
    monkeypatch.setattr(iv,"menu",counted)
    if operation == "split":
        assert iv.first_split(actual,peer) == dict(relation="matched_choices",decisions=48)
    else:
        records = iv.frames(actual,{"zero":peer})
        assert len(records) == 24 and all(r["zero"]["relation"]=="same_choice" for r in records)
    assert calls <= 3 * len(actual[0])


def test_later_frame_never_recovers_a_shared_prefix_after_history_drift():
    actual = continuation(5)
    peer = deepcopy(actual)
    peer[0][3] = dict(choice(3,END,plan=2),turn=2)
    peer[0][7]["automatic_before"] = [{"action":MOVE}]
    records = iv.frames(actual,{"legacy":peer})
    assert [r["legacy"]["relation"] for r in records] == [
        "same_choice","different_choice","unmatched","unmatched","unmatched"]
    assert all(r["legacy"]==dict(relation="unmatched",reason="earlier_transition",first=3)
               for r in records[2:])


def origin_controls(seed=100123, seat=0):
    # Synthetic event envelope around the independently replayable T3 states.
    key = dict(study="engineering", seed=seed, seat=seat, opp="Basic", free_cities="Basic",
               max_turns=3, fog_honest=True, replicate=0, opponent_seed_salt=0)
    paths = iv.causes.read(iv.causes.ROOT / "tools/ttm/tests/fixtures/av2_native_paths.json")
    path, = [entry for entry in paths if (entry["seed"], entry["seat"]) == (seed, seat)]
    states = path["states"]

    def case(variant):
        mode = variant[2]
        row = dict(key=key, native=path["summary"], variant=variant, executor=mode,
                   coverage=dict(decisions=2), ttm_detail=dict(counters=dict(labels_checked=2)))
        events = [dict(schema="av2.event/1", origin="observed", key=key, arm="N",
                       decision=0, plan=None, frame=None, parent=None, order_offset=0, action=None,
                       prefix_len=0, index=None, full_rank=None, refused=None, error=None,
                       units=[], queues=[], resources=[], captures=[],
                       sequence=i, before=deepcopy(states[i]), after=deepcopy(states[i + 1]),
                       status="ai_batch" if i < 6 else "terminal", source="ai_log" if i < 6 else "boundary",
                       turn=i // 2 + 1, seat=i % 2 if i < 6 else seat, end_cause=None if i < 6 else "turn_cap")
                  for i in range(7)]
        events.append(dict(key=key, arm=mode, sequence=0, before=deepcopy(states[0]), after=deepcopy(states[1])))
        return deepcopy(dict(row=row, events=events))
    return {(variant, seed, seat): case(variant) for variant in iv.VARIANTS}


def test_every_engineering_key_has_a_distinct_native_path():
    for seed, seat in product(iv.SEEDS, (0, 1)):
        iv.check_origins(origin_controls(seed, seat))


def test_native_fixture_must_be_the_independently_replayed_one(tmp_path, monkeypatch):
    cases = origin_controls()
    path = tmp_path / "tools/ttm/tests/fixtures/av2_native_paths.json"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"[]")
    monkeypatch.setattr(iv.causes, "ROOT", tmp_path)
    with pytest.raises(ValueError, match="changed direct CIVVIS"):
        iv.check_origins(cases)


@pytest.mark.parametrize("fault", ["pre_finalizer", "batch", "disconnected", "missing", "extra",
                                   "wrong_seat", "source", "turn", "score", "reset", "cause", "origin", "choice"])
def test_a_shared_error_in_all_nine_native_paths_fails_the_direct_control(fault):
    cases = origin_controls(100139, 1)
    iv.check_origins(cases)
    for case in cases.values():
        trace = case["events"]
        if fault == "pre_finalizer":
            trace[6]["after"] = deepcopy(trace[6]["before"])
        elif fault == "batch":
            trace[2]["after"]["game"] = trace[3]["before"]["game"] = "fnv1a64:"+"0"*16
        elif fault == "disconnected":
            trace[4]["before"]["log"] = "fnv1a64:"+"e"*16
        elif fault == "missing":
            del trace[2]
        elif fault == "extra":
            trace.insert(5, deepcopy(trace[4]))
        elif fault == "wrong_seat":
            trace[1]["seat"] = 0
        elif fault == "source":
            trace[2]["source"] = "proposal"
        elif fault == "turn":
            trace[3]["turn"] = 1
        elif fault == "score":
            case["row"]["native"]["score"][0] += 1
        elif fault == "reset":
            trace[0]["before"]["visible"] = trace[-1]["before"]["visible"] = "a"*64
        elif fault == "cause":
            trace[6]["end_cause"] = "finished"
        elif fault == "origin":
            trace[0]["origin"] = "reconstructed"
        elif fault == "choice":
            trace[0].update(action=END, decision=1)
    with pytest.raises(ValueError):
        iv.check_origins(cases)


@pytest.mark.parametrize("fault", ["reset","both","native","path","salt","unnamed","labels","full"])
def test_paired_executor_arms_and_sibling_treatments_require_same_origin(fault):
    cases = origin_controls()
    iv.check_origins(cases)
    item = next(iter(cases.values()))
    native, played = item["events"][0], item["events"][-1]
    if fault in ("reset", "both"):
        played["before"]["visible"] = "5"*64
    if fault == "both":
        native["before"]["visible"] = "5"*64
    if fault == "native":
        item["row"]["native"]["score"][0] += 1
    if fault == "path":
        native["after"]["log"] = "fnv1a64:"+"5"*16
    if fault == "salt":
        item["row"]["key"]["opponent_seed_salt"] = 1
    if fault == "unnamed":
        played["arm"] = "other"
    if fault == "labels":
        item["row"]["ttm_detail"]["counters"]["labels_checked"] = 1
    if fault == "full":
        item["row"]["ttm_detail"]["counters"]["unencoded_choices"] = 1
    with pytest.raises(ValueError):
        iv.check_origins(cases)


def comparison_trace(variant, width, executor="L"):
    """Single decision on a fabricated Screen1 key, including the terminal report."""
    base = completed_turn()
    row = base["row"]
    row.update(key=next(iv.screen_keys(range(760100,760112))), executor=executor, variant=variant)
    row["coverage"]["decisions"] = 1
    menu = [dict(type="move", unit=i, to=[0,0]) for i in range(width-1)]+[END]
    terminal, report = base["events"]
    for n,e in enumerate([terminal,report],1):
        e.update(arm=executor, key=row["key"], sequence=n, decision=1)
    first = dict(terminal, **choice(0, END, menu=menu), sequence=0, status="applied", seat=0)
    base["events"].insert(0,first)
    return base


@pytest.mark.parametrize("name,width", [
    ("M",512), ("M-k-1024",1024), ("F-k-1024",1024), ("F-k-512",512),
    ("F",1025), ("M-k-null",1025),
])
def test_offered_prefix_uses_the_bound_from_each_treatment(name,width):
    case = comparison_trace(name,width)
    actual = iv.transcript(case)
    peer = iv.transcript(deepcopy(case))
    assert len(iv.menu(actual[0][0])) == width
    assert iv.first_split(actual,peer) == {"relation":"matched_choices","decisions":1}
    shorter = iv.transcript(comparison_trace(name, width-1))
    assert iv.first_split(actual,shorter)["relation"] == "different_menu"


@pytest.mark.parametrize("variant,width,mode", [
    ("M",513,"L"), ("M-k-1024",1025,"L"), ("F-k-1024",1025,"L"),
    ("F-k-512",513,"L"), ("U",4,"U"), ("F",4,"R"), ("M-k-null",4,"V"), ("absent",4,"L"),
])
def test_comparison_trace_rejects_wrong_menu_or_planner(variant,width,mode):
    with pytest.raises(ValueError):
        iv.transcript(comparison_trace(variant,width,mode))


def test_untrusted_event_cannot_choose_its_own_width():
    case = comparison_trace("M",513)
    case["events"][0].update(comparison_variant="F")
    with pytest.raises(ValueError):
        iv.transcript(case)
    original = comparison_trace("M-k-null",513)
    original["row"]["key"]["study"] = "engineering"
    with pytest.raises(ValueError):
        iv.transcript(original)
    with pytest.raises(ValueError):
        iv.menu(original["events"][0])


@pytest.mark.parametrize("fault", [
    "skips", "applied", "requested", "refusals", "covered", "decisions",
    "substitution", "fallback", "fog", "native_fog", "missing", "other_arm", "other_variant",
])
def test_unrestricted_requires_every_original_request(fault):
    row = next(r for *_,r in screen_fixture()[-1] if r["variant"] == "U")
    counters = row["ttm_detail"]["counters"]
    if fault in ("skips", "applied", "requested", "refusals"):
        counters["replay_"+fault] += 1
    if fault == "covered":
        row["coverage"]["covered"] = {"attack":4}
    if fault == "decisions":
        row["coverage"]["decisions"] = 3
    if fault == "substitution":
        counters["substitutions"] = 1
    if fault == "fallback":
        row["coverage"]["capture_fallbacks"] = 1
    if fault == "fog":
        counters["teacher_uses_player_observation"] = False
    if fault == "missing":
        del counters["replay_skips"]
    if fault == "native_fog":
        row["native_detail"]["counters"]["teacher_probe_uses_player_observation"] = 0
    if fault == "other_arm":
        row["executor"] = "M"
    if fault == "other_variant":
        row["variant"] = "U-site"
    with pytest.raises(ValueError):
        iv.execution.unrestricted([row])


def test_matching_summaries_do_not_hide_unrestricted_economy_and_fallback_drift():
    rows = [deepcopy(r) for *_,r in screen_fixture()[-1] if r["variant"] == "U"]
    rows[0]["ttm_detail"]["counters"]["ai_fallbacks"] += 1
    rows[0]["ttm_detail"]["snapshots"][0]["power"] = [11,9]
    rows[1]["ttm"] = dict(rows[1]["ttm"],score=[45,60])
    report = iv.execution.unrestricted(rows)
    assert report["matched"] == 70 and report["orders"] == 288
    assert report["discrepancies"] == [
        dict(key=rows[0]["key"], fields=["counters.ai_fallbacks", "snapshots"]),
        dict(key=rows[1]["key"], fields=["summary.score"]),
    ]


def test_unrestricted_baseline_does_not_accept_missing_or_repeated_cases():
    row = next(r for *_,r in screen_fixture()[-1] if r["variant"] == "U")
    row.update(key=dict(row["key"], study="C", seed=10000), variant="controls")
    assert iv.execution.unrestricted([row])["matched"] == 1
    with pytest.raises(ValueError):
        iv.execution.unrestricted([row,deepcopy(row)])
    with pytest.raises(ValueError):
        iv.execution.unrestricted([])


def test_verdict_and_winner_partitions_keep_stalls_and_unreachable_separate():
    roster, rows = panel()
    targets = [(k, a) for k, _, bits, a, _ in rows if bits == (0, 1)]
    for (key, arm), verdict in zip(targets, (5, 6, 3, 3, 1)):
        winner = {3: 1-key["seat"]}.get(verdict)
        arm.update(verdict=verdict, winner=winner, turn=75)
    # An eliminated side can receive a military loss without a declared winner.
    targets[3][1]["winner"] = targets[3][0]["seat"]
    i = next(i for i, (k, _, bits, _, _) in enumerate(rows) if bits == (0, 1) and k["seed"] == 150)
    rows[i] = (*rows[i][:3], None, "no matching prefix")
    result = iv.paired_panel(roster, rows, factors=("a", "b"), replicates=2)["cells"]["01"]
    assert result["observed"] == 11 and result["unreachable"] == 1
    assert result["verdicts"] == dict(military_capital_win=0, military_capital_loss=1,
                                      draw_turn_cap=6, unfounded_capital_end=2, peaceful_transfer_end=0,
                                      policy_stall=1, opponent_stall=1)
    assert result["winners"] == dict(teacher=1, opponent=1, none=9)


def test_streamed_keys_and_summaries_are_snapshotted_at_validation():
    roster, rows = panel()
    expected = iv.paired_panel(roster, rows, factors=("a", "b"), replicates=2)

    def assignments():
        scratch = {}
        for key, origin in roster:
            scratch.update(key)
            yield scratch, origin

    def observations():
        scratch = {}
        for key, origin, bits, arm, reason in rows:
            scratch.update(arm)
            yield key, origin, bits, scratch, reason

    for a, r in ((roster, observations()), (assignments(), rows)):
        assert iv.paired_panel(a, r, factors=("a", "b"), replicates=2) == expected


def test_streamed_screen_snapshots_controls_costs_and_trajectories():
    maps, roster, rows = screen_fixture()

    def assignments():
        control = {}
        for key, origin, native in roster:
            control.update(native)
            yield key, origin, control
        control["turn"] = 1

    def outcomes():
        scratch = {}
        for design, settings, origin, row in rows:
            scratch.update(deepcopy(row))
            yield design, settings, origin, scratch
            scratch["ttm"]["score"][0] = -1
            scratch["ttm_detail"]["cpu_ns"] = 1700
            scratch["native_detail"]["growth"][0] = 100

    result = iv.screen_panel(maps, assignments(), outcomes())
    for opp, n in (("Basic", 24), ("Random", 48)):
        variants = result["panels"][opp]["variants"]
        assert variants["U"]["cpu_ns"] == n * 7
        assert variants["M"]["cpu_ns"] is None
        assert variants["U-exact-queue"]["paired"]["military_wins"] == n // 12
        t = variants["U-exact-queue"]["trajectory"]
        assert t["pairs"] == n
        assert t["horizons"][1]["at_risk"] == dict(native=n, ttm=n, both=n)
        assert t["horizons"][2]["at_risk"] == dict(native=n, ttm=n-n//12, both=n-n//12)
        assert t["horizons"][-1]["metrics"]["score"]["ttm"] == [30, 40]


@pytest.mark.parametrize("invalid", ["zero_budget", "carry", "risk", "spend", "missing_point"])
def test_screen_rejects_bad_trajectories_and_treatment_budgets(invalid):
    maps, roster, rows = screen_fixture()
    row = next(r for _, _, _, r in rows if r["variant"] == "M-R-0-checkpoint")
    detail = row["ttm_detail"]
    snapshots = detail["snapshots"]
    if invalid == "zero_budget":
        detail["replans"] = 1
        detail["counters"]["plans"] += 1
    elif invalid == "carry":
        snapshots[-1]["power"] = [111, 1]
    elif invalid == "risk":
        snapshots[0]["at_risk"] = False
    elif invalid == "spend":
        snapshots[1]["spend"] = [0, 4000]
    elif invalid == "missing_point":
        snapshots.pop()
    with pytest.raises(ValueError):
        iv.screen_panel(maps, roster, rows)


def _screen_specs():
    """Serialize the same field order as runner::Inputs::resolve, with invented provenance."""
    c = iv.causes
    plan = iv.contrast_plan()
    _, sample = c.read(c.ROOT / "tools/ttm/tests/fixtures/av2_screen1_designs.json")
    build = dict(repo_commit="e"*40, clean=True, civvis_commit=c.PIN, submodule_clean=True,
                 cargo_lock_sha256="1"*64, civvis_lock_sha256="2"*64, scripts_config_sha256="3"*64,
                 binary_sha256="4"*64, rustc="fixture", platform="mock", profile="release",
                 rustflags="", features=c.FEATURES, rules_fingerprint="mock")
    shared = dict(build_sha256=c.digest(build), protocol_sha256="5"*64, workers=1,
                  split_sha256="6"*64, inputs_sha256={"control":"7"*64})
    seeds = list(range(760100,760112))
    runs = {}
    for panel in plan["panels"]:
        opp = panel["opp"]
        for label, treatment in plan["variants"].items():
            mode = treatment.get("mode","U")
            profile = treatment["profile"]
            settings = dict(contrast_sha256=plan["design_sha256"], intervention_diagnostics=1)
            config = dict(sample["config"], max_turns=panel["max_turns"],
                          seats=["Advanced" if profile=="U" else "Learner",opp,"Basic"])
            if profile != "U":
                config.update(k_max=treatment["k"] or 2**32-1, order_cap=treatment["cap"] or 2**32-1)
                settings["teacher"] = {k:treatment[k] for k in ("extra","fresh_per_turn","mode")}
            settings["treatment"] = dict(sorted(treatment.items()))
            design = dict(sample,config=config,arms=["N",mode],executor=mode,variant=label,
                          profile=profile,settings=settings)
            if profile != "M":
                design.update(encoder="none",vocabulary=[])
            spec = dict(schema="av2.run/1", build=build, build_sha256=c.digest(build),
                        executor_sha256=c.digest([build["repo_commit"],mode,settings]),
                        command="interventions", workers=1, protocol_sha256=shared["protocol_sha256"],
                        split_sha256=shared["split_sha256"], inputs_sha256=shared["inputs_sha256"],
                        design=design,design_sha256=c.digest(design),seeds=seeds,
                        seed_plan_sha256=c.digest([seeds,"screen1",[True],config]))
            runs[opp,label] = spec
    return seeds, shared, runs


def _wire(specs):
    return [(iv.causes.digest(v),iv.causes.compact(v)) for v in specs.values()]


def test_all_rust_designs_and_reversed_outcomes_bind_to_one_committed_grid():
    seeds, shared, specs = _screen_specs()
    maps, assignment, rows = screen_fixture()
    assert tuple(seeds) == maps
    runs = {slot:iv.causes.digest(spec) for slot,spec in specs.items()}
    observed = [(runs[row["key"]["opp"],row["variant"]], origin,
                 dict(row,run_sha256=runs[row["key"]["opp"],row["variant"]])) for _,_,origin,row in rows]
    panel = iv.verified_screen_panel(maps, assignment, reversed(observed), reversed(_wire(specs)), **shared)
    assert panel["promotion"]=="HOLD" and panel["outcomes"]==4032
    assert panel["runs"]=={opp:{n:r for (o,n),r in runs.items() if o==opp} for opp in ("Basic","Random")}
    run, origin, row = observed[0]
    for incorrect in (runs["Random",row["variant"]], runs["Basic","M"], "f"*64):
        assert incorrect != run
        for path, claimed in ((run,incorrect),(incorrect,run),(incorrect,incorrect)):
            with pytest.raises(ValueError, match="run identity"):
                iv.verified_screen_panel(maps,assignment,[(path,origin,dict(row,run_sha256=claimed))],
                                         _wire(specs),**shared)


@pytest.mark.parametrize("field", ["width","cap","vocabulary","build","clean","executor","seed",
                                   "workers","command","profile","split","protocol","hash","inputs",
                                   "duplicate","partial","duplicate_key","trailing","order"])
def test_rehashed_or_detached_screen_spec_cannot_relabel_a_trial(field):
    c = iv.causes
    seeds, shared, specs = _screen_specs()
    s = specs["Basic","M"]
    d = s["design"]
    if field=="width": d["config"]["width"] += 1
    elif field=="cap": d["config"]["order_cap"] = 128
    elif field=="vocabulary": d["vocabulary"] = d["vocabulary"][1:]
    elif field=="build": s["build"] = dict(s["build"],binary_sha256="8"*64)
    elif field=="clean":
        s["build"]["clean"] = False
        shared["build_sha256"] = c.digest(s["build"])
        for spec in specs.values():
            spec["build_sha256"] = shared["build_sha256"]
    elif field=="executor": s["executor_sha256"] = "0"*64
    elif field=="seed": s["seeds"] = list(reversed(seeds))
    elif field=="workers": s["workers"] = True
    elif field=="command": s["command"] = "screen"
    elif field=="profile": d["profile"] = "F"
    elif field=="split": s["split_sha256"] = "0"*64
    elif field=="protocol": s["protocol_sha256"] = "0"*64
    elif field=="inputs": s["inputs_sha256"] = {}
    elif field=="order": specs["Basic","M"] = dict(reversed(s.items()))
    s["design_sha256"] = c.digest(d)
    s["build_sha256"] = c.digest(s["build"])
    s["seed_plan_sha256"] = c.digest([s["seeds"],"screen1",[True],d["config"]])
    wire = _wire(specs)
    run, raw = wire[0]
    if field=="hash": wire[0] = "0"*64, raw
    elif field=="duplicate": wire[-1] = wire[0]
    elif field=="partial": wire.pop()
    elif field=="duplicate_key": wire[0] = run,b'{"workers":2,' + raw[1:]
    elif field=="trailing": wire[0] = run,raw+b'\n'
    with pytest.raises(ValueError, match="run digest|screen1 build|screen1 run|screen1 design|Rust design grid|duplicate JSON"):
        iv.verified_screen_panel(seeds, [], [], wire, **shared)
