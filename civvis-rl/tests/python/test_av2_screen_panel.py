"""Invented Screen1 receipts and serial markers only. No campaign or constructors."""
from hashlib import sha256
from itertools import groupby
from weakref import ref

import pytest

from scripts.av2 import boundary, causes, interventions, replay_receipts, screen_evidence, screen_panel, screen_shards
from test_av2_screen_evidence import _executors, _write_shard, bindings, directory, unopened
from test_av2_screen_receipts import DRAFT, _case
from test_av2_screen_starts import SEEDS, markers, specs


@pytest.fixture
def design(monkeypatch):
    # Use the registered synthetic wire fixture without consulting any archives.
    monkeypatch.setattr(interventions, "contrast_plan", lambda: DRAFT)
    monkeypatch.setattr(replay_receipts, "_tags", lambda: {"end_turn", "fortify"})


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


def _refused_fortify(row, events):
    # The replay refused the request, then ended via the separate fallback.
    batch = next(e for e in events if e["source"] == "proposal")["resources"][0]["after"]
    action = dict(type="fortify", unit=9)
    batch["requests"][0].update(requested=action, attempts=[dict(action=action, error="unit missing")])
    batch["proposal"]["log"] = boundary.log_after(batch["before"]["log"], [[row["key"]["seat"], action]])
    batch["history"]["refused"] = [action]
    batch.update(after_ai=batch["before"].copy(), fallback=True)
    row["coverage"].update(requested={"fortify": 1}, covered={}, refusals=[[1, action]])
    row["ttm_detail"]["counters"].update(ai_fallbacks=1, replay_applied=0, replay_refusals=1)


def test_disk_receipts_through_paired_reduction(directory, bindings, markers, controls):
    """Use the tracked design and action inventory through all readers, without mocks."""
    assert interventions.contrast_plan() == DRAFT
    control_file = directory.parent / "independent.jsonl"
    control_file.write_bytes(_control_bytes(_raw_control(key) for key, *_ in reversed(controls)))
    fixed = screen_panel.read_controls(control_file, SEEDS, expected_sha256=causes.sha(control_file))
    assert fixed == [tuple(record) for record in reversed(controls)]

    groups = groupby(_executors(markers), lambda m: (m["run_sha256"], m["key"]["seed"]))
    for (run, seed), group in groups:
        cases = []
        for marker in group:
            key, name = marker["key"], marker["variant"]
            _, _, _, row, trace = _case(name, key["seat"], key["opp"])
            row.update(key=key, run_sha256=run)
            events = [dict(e, key=key) for e in trace]
            if name == "U-site":
                _refused_fortify(row, events)
            if name == "M-V-1-checkpoint" and key["opp"] == "Basic" and key["seat"] == 1:
                _recover_end(row, events)
            cases.append((key, row, events))
        _write_shard(directory / run / str(seed), cases)

    result = screen_panel.verify(directory, assignments=fixed, include_replans=True, **bindings)
    follow = result["continuations"]
    assert follow["comparisons"] == 864 and follow["promotion"] == "HOLD"
    assert result["outcomes"] == 4032 and result["promotion"] == "HOLD"
    for opp, count in (("Basic", 24), ("Random", 48)):
        by_name = follow["panels"][opp]
        assert set(by_name) == {n for n, spec in DRAFT["variants"].items() if spec.get("extra")}
        for name, arm in by_name.items():
            expected = 12 if opp == "Basic" and name == "M-V-1-checkpoint" else 0
            assert len(arm["cases"]) == count and arm["extra_plans"] == arm["recovered"] == expected
            if expected:
                [sample] = arm["comparisons"]
                assert sample["frames"] == 12 and sample["recovered"]
                assert sample["legacy"]["relation"] == sample["zero"]["relation"] == "same_choice"
                for case in arm["cases"]:
                    witness = dict(turn=1, plan=2, decision=0, comparison=0)
                    assert case["frames"] == ([witness] if case["key"]["seat"] == 1 else [])
            else:
                assert arm["comparisons"] == []
            assert all(c["peers"]["legacy"]["split"] == "matched_choices" for c in arm["cases"])
        assert by_name["M-R-2-fresh"]["controls"] == dict(legacy="M", zero="M-R-0-fresh", peer="M-V-2-fresh")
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
                _refused_fortify(row, events)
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
        with pytest.raises(ValueError, match="missing observed AI batch" if failure == "final_receipt" else "final checksum"):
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


def _recover_end(row, events):
    """First proposal is missing, the replan chooses the same end as all controls."""
    report = events[-1]["resources"][0]["after"]
    report.update(plans=2, ai_clones=2, rollbacks=1, unchanged=1, unusable=1,
                  replan_requests=1, replan_decisions=1, recovered=1)
    report["ledger"][0]["plan"] = 2
    report["ledger"].insert(0, dict(plan=1, offset=0, action=dict(type="fortify", unit=9),
                                    status="unoffered"))
    report["attempts"][0]["selection"]["plan"] = 2
    for event in events:
        if event["plan"] is not None:
            event["plan"] = 2
            if event["index"] is not None:
                event["frame"] = 1
    arm = row["ttm_detail"]
    arm["replans"] = 1
    counters = arm["counters"]
    del counters["turns_with_1_plans"]
    counters.update(turns_with_2_plans=1, **{k: report[k] for k in counters.keys() & report.keys()})
    row["coverage"]["requested"]["fortify"] = 1


def test_recovered_frame_has_a_fully_verified_counterpart_in_all_three_arms():
    from scripts.av2 import continuations, screen_receipts, screen_replans

    name = "M-V-1-checkpoint"
    group = {}
    for arm in (name, *continuations.controls(name).values()):
        run, spec, key, row, events = _case(arm)
        if arm == name:
            _recover_end(row, events)
        screen_receipts.verify(run, spec, key, row, events)
        group[arm] = dict(row=row, events=events)
    report = continuations.verified_compare(name, group)
    _, [match] = screen_replans._compare_cases([report])
    assert match["recovered"] and match["first"]["decision"] == 0
    assert all(match[role]["relation"] == "same_choice" and match[role]["same_proposal"]
               for role in report["controls"])


def test_extra_frames_keep_their_joint_match_including_unused_and_unmatched():
    from scripts.av2 import continuations, screen_replans
    from test_av2_continuations import VARIANT, ZERO, cases

    group = cases()
    report = continuations.compare(VARIANT, group)
    _, counts = screen_replans._compare_cases([report])
    assert counts[0]["frames"] == 1 and not counts[0]["recovered"]
    assert counts[0]["legacy"] == {"relation": "no_selection"}
    assert counts[1]["frames"] == 1 and counts[1]["recovered"]
    assert counts[1]["legacy"]["same_action"] and counts[1]["zero"]["same_action"]
    assert not counts[1]["legacy"]["same_proposal"] and counts[1]["peer"]["same_proposal"]
    assert counts[1]["first"]["plan"] == 3
    assert counts[1]["refused"] is False
    # An earlier split makes attribution against zero unavailable, even if
    # the same order happens to appear later.
    choice = next(e for e in group[ZERO]["events"] if e["index"] is not None)
    offer = causes.fields(choice)["offered_prefix"][0]
    offer.append(dict(type="fortify", unit=7))
    choice["prefix_len"] += 1
    _, changed = screen_replans._compare_cases([continuations.compare(VARIANT, group)])
    assert changed[1]["zero"] == {"relation": "unmatched", "reason": "earlier_transition"}
    assert changed[1]["legacy"] == counts[1]["legacy"]


def test_second_pass_never_uses_a_changed_manifest(tmp_path):
    from scripts.av2 import screen_replans
    run, spec, key, _, _ = _case("M")
    folder = tmp_path / run / str(key["seed"])
    folder.mkdir(parents=True)
    manifest = folder / "sha256.json"
    manifest.write_bytes(b"one")
    index = screen_replans.Index(tmp_path)
    index.record(run, spec, key)
    manifest.write_bytes(b"two")
    with pytest.raises(ValueError, match="changed between"):
        list(index.read("M", key["opp"], key["seed"]))


@pytest.mark.parametrize("role", ["selected", "legacy", "zero", "peer"])
def test_last_shard_in_each_role_must_finish_on_the_same_commitment(tmp_path, monkeypatch, role):
    from scripts.av2 import screen_replans

    selected = "M-V-2-checkpoint"
    index = screen_replans.Index(tmp_path)
    arms = dict(selected=selected, **index.controls[selected])
    for name in arms.values():
        batch = []
        for seat in (0, 1):
            run, spec, key, row, events = _case(name, seat, "Basic")
            batch.append((key, row, events))
        path = tmp_path / run / str(key["seed"])
        path.mkdir(parents=True)
        _write_shard(path, batch)
        index.record(run, spec, key)
    iterate = screen_shards.iter_shard

    def changed(folder, run, spec, seed):
        yield from iterate(folder, run, spec, seed)
        # A manifest swap after the shard's own last checksum must still
        # invalidate any reports already computed from other arms.
        if spec["design"]["variant"] == arms[role]:
            (folder / "sha256.json").write_bytes(b"replaced")

    monkeypatch.setattr(screen_shards, "iter_shard", changed)
    reports = index._reports(selected, "Basic", [key["seed"]])
    assert [next(reports)["key"]["seat"] for _ in range(2)] == [0, 1]
    with pytest.raises(ValueError, match="changed during comparison"):
        next(reports)


def test_second_pass_holds_at_most_four_histories_and_four_offers(tmp_path, monkeypatch):
    from scripts.av2 import screen_replans

    class Buffer(list):
        pass

    index = screen_replans.Index(tmp_path)
    name = "M-V-2-checkpoint"
    alive = []
    done = []
    for arm in [name, *index.controls[name].values()]:
        run, spec, key, _, _ = _case(arm, 0, "Basic")
        folder = tmp_path / run / str(key["seed"])
        folder.mkdir(parents=True)
        (folder / "sha256.json").write_bytes(b"sealed")
        index.record(run, spec, key)

    def tracked(path, run, spec, seed):
        arm = spec["design"]["variant"]
        for seat in (0, 1):
            # Other readers can still be suspended on their first seat,
            # but each stream must release its own prior buffers.
            assert all(history() is None and menu() is None for a, history, menu in alive if a == arm)
            assert sum(history() is not None for _, history, _ in alive) < 4
            assert sum(menu() is not None for _, _, menu in alive) < 4
            _, _, use, row, events = _case(arm, seat, "Basic")
            if arm == name:
                _recover_end(row, events)
            events = Buffer(events)
            offer = next(e for e in events if e["index"] is not None)["resources"][0]
            menu = offer["before"] = Buffer(offer["before"])
            alive.append((arm, ref(events), ref(menu)))
            yield use, row, events
            del events, row, offer, menu
        done.append(arm)

    monkeypatch.setattr(screen_shards, "iter_shard", tracked)
    cases, _ = screen_replans._compare_cases(index._reports(name, "Basic", [key["seed"]]))
    assert len(cases) == 2 and len(done) == 4 and len(alive) == 8
    assert all(history() is None and menu() is None for _, history, menu in alive)


def _raw_control(key, **options):
    _, _, _, row, trace = _case("M", key["seat"], key["opp"], **options)
    return dict(key=key, native=row["native"], native_detail=row["native_detail"],
                events=[dict(event, key=key) for event in trace if event["arm"] == "N"])


def _control_bytes(records):
    return b"".join(causes.compact(record) + b"\n" for record in records)


def test_read_controls_checks_the_entire_file_including_the_last_clock(tmp_path, controls):
    path = tmp_path / "independent.jsonl"
    records = [_raw_control(key) for key in interventions.screen_keys(SEEDS)]
    path.write_bytes(_control_bytes(records))
    expected = sha256(path.read_bytes()).hexdigest()
    assert screen_panel.read_controls(path, SEEDS, expected_sha256=expected) == list(map(tuple, controls))
    # The treatment comparison must ignore timers, the custody hash must bind them.
    records[-1]["native_detail"]["wall_ns"] += 1
    path.write_bytes(_control_bytes(records))
    with pytest.raises(ValueError, match="commitment"):
        screen_panel.read_controls(path, SEEDS, expected_sha256=expected)
    expected = sha256(path.read_bytes()).hexdigest()
    assert screen_panel.read_controls(path, SEEDS, expected_sha256=expected) == list(map(tuple, controls))


def test_read_controls_accepts_opening_wrap_and_cap_and_preserves_order(tmp_path):
    path = tmp_path / "independent.jsonl"
    keys = list(interventions.screen_keys(SEEDS))[::-1]
    records = [_raw_control(key) for key in keys]
    assert keys[0]["seat"] == 1
    for idx, opts in enumerate((dict(reset=True), dict(wrap=True), dict(capped=True))):
        records[idx] = _raw_control(keys[idx], **opts)
    # Finishing in the transition to T26 carries the final values at T25.
    records[1]["native_detail"]["snapshots"][0]["terminal"] = True
    path.write_bytes(_control_bytes(records))
    results = screen_panel.read_controls(path, SEEDS, expected_sha256=causes.sha(path))
    assert [key for key, *_ in results] == keys
    assert [summary["turn"] for _, _, summary, _ in results[:3]] == [1, 26, 101]
    records[1]["native_detail"]["snapshots"][0]["terminal"] = False
    path.write_bytes(_control_bytes(records))
    with pytest.raises(ValueError, match="terminal carry"):
        screen_panel.read_controls(path, SEEDS, expected_sha256=causes.sha(path))


@pytest.mark.parametrize("fault", [
    "partial", "blank", "duplicate_field", "duplicate", "missing", "extra", "salt", "pair",
    "foreign_event", "tertiary_start", "clock", "nonempty_reset", "batch", "verdict",
    "judge", "debit", "teacher_probe", "snapshot", "end", "late_refusal", "bool", "shape",
])
def test_read_controls_rejects_corrupt_even_recommitted_native_evidence(tmp_path, fault):
    records = [_raw_control(key) for key in interventions.screen_keys(SEEDS)]
    last = records[-1]
    detail, events = last["native_detail"], last["events"]
    if fault == "duplicate":
        records[-1] = records[0]
    elif fault == "missing":
        records.pop()
    elif fault == "extra":
        records.append(last)
    elif fault == "salt":
        last["key"]["opponent_seed_salt"] ^= 1
    elif fault == "pair":
        last["ttm"] = last["native"]
    elif fault == "foreign_event":
        events[1]["arm"] = "U"
    elif fault == "tertiary_start":
        events[0]["seat"] = 2
    elif fault == "clock":
        detail["cpu_ns"] = -1
    elif fault == "nonempty_reset":
        events[0]["before"]["log"] = "fnv1a64:0123456789abcdef"
    elif fault == "batch":
        events[1]["before"]["visible"] = "f"*64
    elif fault == "verdict":
        last["native"]["verdict"] = 0
    elif fault == "judge":
        detail["counters"]["judge_batches"] += 1
    elif fault == "debit":
        detail["counters"]["teacher_gold_milli"] += 1
    elif fault == "teacher_probe":
        detail["counters"]["teacher_probe_uses_player_observation"] = 0
    elif fault == "snapshot":
        detail["snapshots"][-1]["power"] = [1.0, -2.0]
    elif fault == "end":
        events[-1]["end_cause"] = "turn_cap"
    elif fault == "late_refusal":
        events[-1]["refused"] = True
    elif fault == "bool":
        events[0]["seat"] = False
    elif fault == "shape":
        events[-1]["other"] = 1
    data = _control_bytes(records)
    if fault == "partial":
        data = data[:-1]
    elif fault == "blank":
        data += b"\n"
    elif fault == "duplicate_field":
        data = b'{"key":null,' + data[1:]
    path = tmp_path / "native.jsonl"
    path.write_bytes(data)
    with pytest.raises(ValueError):
        screen_panel.read_controls(path, SEEDS, expected_sha256=causes.sha(path))
