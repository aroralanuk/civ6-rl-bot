"""Task 27 uses synthetic cases and frozen public controls. No simulator starts."""
import gzip
import json
import sys
from collections import Counter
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
    counts = {"attribution_diagnostics": 2, "applied_kind.attack": 1, "attack.historical_missing": 2,
              "attack.absent": 2, "attack.absent_unowned": 2,
              "requested": 5, "primary.missing": 2, "primary.advanced": 1,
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


@pytest.mark.parametrize("mutation", [
    {"exact_applied": 2, "expansion_arrivals": 0, "skipped_exact": 3, "expansion_steps": 0,
     "partial_expansions": 1},
    {"applied_kind.attack": 0, "applied_kind.move_to": 1},
    {"attack.miss_birth.buy": 1, "attack.miss_birth.trained": 1},
    {"attack.cutoff_unowned": 1}, {"attack.overflow_unowned": 1},
    {"attack.missing": 1, "attack.wrong_owner": 1},
    {"attack.absent_unowned": 1, "attack.historical_missing": 1},
    {"attack.historical_missing": 1}, {"production.same_front": 1},
    {"attack.absent": 1}, {"attribution_diagnostics": 3},
])
def test_independent_margins_cannot_hide_inconsistent_subsets(mutation):
    row = sample()
    row["ttm_detail"]["counters"].update(mutation)
    with pytest.raises(ValueError):
        c.check_m(row)


def test_cross_tab_matches_all_four_production_axes():
    row = sample()
    counts = row["ttm_detail"]["counters"]
    counts.update({"requested": 6, "skipped_exact": 5, "four_checks": 5,
                   "primary.missing": 3, "kind.produce.missing": 1, "flag.missing": 3,
                   "production.cross.unit.absent.absent.missing": 1, "production.real.absent": 1,
                   "production.view.absent": 1, "production.primary.missing": 1,
                   "production.changes.0": 1, "production.family.unit": 1})
    row["coverage"]["requested"]["produce"] = 1
    row["coverage"]["produce"]["scout"] = 1
    c.check_m(row)
    del counts["production.cross.unit.absent.absent.missing"]
    counts["production.cross.wonder.present.invisible.exact"] = 1
    with pytest.raises(ValueError):
        c.check_m(row)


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


def test_workers_are_bound_to_the_reviewed_reference_set_only(monkeypatch):
    runs = {str(i): dict(workers=1, build_sha256="build", protocol_sha256="protocol",
                         design=dict(settings={})) for i in range(9)}
    assert c.reference_version(runs) == 1
    for r in runs.values():
        r["workers"] = 6
    with pytest.raises(ValueError, match="unreviewed"):
        c.reference_version(runs)
    monkeypatch.setattr(c, "PARALLEL_REFERENCE", c.digest(sorted(runs)))
    assert c.reference_version(dict(reversed(runs.items()))) == 1
    runs["0"]["workers"] = 1
    with pytest.raises(ValueError, match="mixed"):
        c.reference_version(runs)
    for r in runs.values():
        r["workers"] = 1
        r["design"]["settings"]["reference_diagnostics"] = 2
    assert c.reference_version(runs) == 2
    for key, value in (("build_sha256", "other"), ("protocol_sha256", "other"),
                       ("design", dict(settings={}))):
        altered = deepcopy(runs)
        altered["0"][key] = value
        with pytest.raises(ValueError, match="mixed"):
            c.reference_version(altered)


@pytest.mark.parametrize("change", ["none", "binary", "rules", "protocol", "inputs", "receipt",
                                    "started", "extra_worker", "vocabulary", "bytes"])
def test_preview_is_the_exact_report_manifest_before_reservation(tmp_path, monkeypatch, change):
    monkeypatch.delenv("AV2_WORKERS", raising=False)
    root = tmp_path / "campaign"
    root.mkdir()
    lab = tmp_path / "lab"
    lab.write_bytes(b"fixture")
    protocol = dict(initializer=dict(rules_fingerprint="fixture"))
    (root / "protocol.json").write_bytes(c.compact(protocol))
    binding = {"split.json": "a"*64, "protocol.json": c.sha(root / "protocol.json")}
    monkeypatch.setattr(c, "evidence", lambda r: (binding, {}, {}, {}))
    (root / c.BINDING).write_bytes(c.compact(binding))
    inputs = {**binding, c.BINDING: c.sha(root / c.BINDING)}
    build = dict(repo_commit="b"*40, clean=True, submodule_clean=True, civvis_commit=c.PIN,
                 features=c.FEATURES, binary_sha256=c.sha(lab), cargo_lock_sha256="2"*64,
                 civvis_lock_sha256="3"*64, scripts_config_sha256="4"*64,
                 rules_fingerprint="other" if change == "rules" else "fixture",
                 platform="fixture", rustc="fixture")
    d = dict(variant="M", executor="L", config={"order_cap": 64}, vocabulary=["warrior"],
             settings=dict(starts=["N", "M", "M-toggle"], primary=list(c.PRIORITY)))
    monkeypatch.setitem(c.DESIGNS, "M", c.digest(d))
    d["settings"]["attribution_diagnostics"] = 2
    if change == "vocabulary":
        d["vocabulary"].append("builder")
    if change == "inputs":
        inputs.pop(c.BINDING)
    if change == "binary":
        lab.write_bytes(b"replacement")
    if change == "receipt":
        (root / c.BINDING).write_bytes(c.compact(binding) + b"\n")
    if change == "started":
        (root / "causes").mkdir()
    spec = dict(schema="av2.run/1", workers=2 if change == "extra_worker" else 1,
                seeds=c.PANEL, command="causes", split_sha256=binding["split.json"],
                protocol_sha256="0"*64 if change == "protocol" else c.digest(protocol),
                inputs_sha256=inputs, build=build, build_sha256=c.digest(build),
                design=d, design_sha256=c.digest(d),
                seed_plan_sha256=c.digest([c.PANEL, "C", [False, True], d["config"]]),
                executor_sha256=c.digest([build["repo_commit"], d["executor"], d["settings"]]))
    path = tmp_path / "preview.json"
    path.write_bytes(c.compact(spec) + (b"\n" if change == "bytes" else b""))
    if change == "none":
        assert c.check_plan(root, path, lab, workers=1) == c.digest(spec)
        with pytest.raises(ValueError, match="worker"):
            c.check_plan(root, path, lab)
        for n in (2, 3, 4):
            parallel = dict(spec, workers=n)
            path.write_bytes(c.compact(parallel))
            assert c.check_plan(root, path, lab, workers=n) == c.digest(parallel)
            with pytest.raises(ValueError, match="worker"):
                c.check_plan(root, path, lab, workers=1)
        assert c.check_plan(root, path, lab) == c.digest(parallel)
        monkeypatch.setenv("AV2_WORKERS", "2")
        with pytest.raises(ValueError, match="worker"):
            c.check_plan(root, path, lab)
        assert c.check_plan(root, path, lab, workers=4) == c.digest(parallel)
    else:
        with pytest.raises(ValueError):
            c.check_plan(root, path, lab, workers=1)
    assert (root / "causes").exists() == (change == "started")
    assert not (root / "ledger.jsonl").exists()


def test_only_the_version_marker_may_change_a_frozen_design(tmp_path, monkeypatch):
    build = dict(repo_commit="b" * 40, clean=True, submodule_clean=True, civvis_commit=c.PIN,
                 features=c.FEATURES, binary_sha256="1"*64, cargo_lock_sha256="2"*64,
                 civvis_lock_sha256="3"*64, scripts_config_sha256="4"*64,
                 rules_fingerprint="fixed", platform="fixture", rustc="fixture")
    d = dict(variant="E0", executor="script", arms=["U","E0"], config={"order_cap": 100},
             settings={"starts": ["U","E0"]})
    monkeypatch.setitem(c.DESIGNS, "E0", c.digest(d))
    def validate(workers):
        command = "causes" if d["variant"] == "M" else "reference"
        s = dict(schema="av2.run/1", workers=workers, seeds=c.PANEL, command=command,
                 protocol_sha256="0"*64, split_sha256="split", inputs_sha256={},
                 build=build, build_sha256=c.digest(build), design=d, design_sha256=c.digest(d),
                 seed_plan_sha256=c.digest([c.PANEL, "C", [False, True], d["config"]]),
                 executor_sha256=c.digest([build["repo_commit"], d["executor"], d["settings"]]))
        path = tmp_path / "run.json"
        path.write_bytes(c.compact(s))
        c.run_spec(path, c.digest(s), d["variant"], "split")
    validate(1)
    validate(6)
    for invalid in (0, True, 2, 6.0):
        with pytest.raises(ValueError):
            validate(invalid)
    for version in (1, 2.0, True, 3, None):
        d["settings"]["reference_diagnostics"] = version
        with pytest.raises(ValueError):
            validate(1)
    d["settings"]["reference_diagnostics"] = 2
    validate(1)
    d["settings"]["starts"].reverse()
    d["arms"].reverse()
    with pytest.raises(ValueError):
        validate(1)
    d.update(variant="M", executor="L", arms=["N", "M"],
             settings=dict(starts=["N", "M", "M-toggle"], primary=list(c.PRIORITY)))
    monkeypatch.setitem(c.DESIGNS, "M", c.digest(d))
    with pytest.raises(ValueError):
        validate(1)
    d["settings"]["attribution_diagnostics"] = 2
    for workers in (1, 2, 3, 4):
        validate(workers)
    for workers in (0, True, 4.0, 5, 6):
        with pytest.raises(ValueError):
            validate(workers)


def test_reference_reader_checks_each_omission_class_before_accounting():
    key = next(c.keys())
    r = dict(key=key, variant="F-exact", native_detail=dict(id="N"),
             ttm_detail=dict(id="F-exact", counters=dict(unlisted=2, unlisted_refused=1,
                                                          unlisted_executable=1)))
    events = [dict(arm="F-exact", key=key, schema="av2.event/1", status="terminal", sequence=0)]
    with pytest.raises(ValueError, match="unlisted witnesses"):
        c.inspect_reference(r, events, Counter())


def test_first_log_location_carries_ai_batch_scope_and_relative_offset():
    e = dict(status="first_log_difference", source="ai_log", order_offset=0, sequence=1,
             turn=4, seat=1, arm="F-exact", decision=2, plan=None, action={"type":"move"},
             resources=[dict(field="state", before={"log_len": 14}, after={"log_len": 18}),
                        dict(field="common_prefix", before=16, after=16)])
    found = c.location(e)
    assert found["order_offset"] == 2 and found["state_scope"] == "ai_batch"
    assert e["order_offset"] == 0
    e.update(status="native_first_log", arm="M", order_offset=2)
    e["resources"][-1].update(field="aligned", after=4)
    assert c.location(e)["state_scope"] == "ai_batch"
    e["order_offset"] = 1
    with pytest.raises(ValueError, match="offset"):
        c.location(e)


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


def receipt_fixture(root, directory, build):
    """Fabricate the coordinator's public receipts without a simulator."""
    if not (directory / "run.json").exists():
        (directory / "run.json").write_bytes(c.compact(dict(workers=1, build=build)))
    dev = root.parent / "dev"
    dev.mkdir()
    starts = list(c.schedule())
    engineering = [dict(role="engineering",kind="game",row=None,episode=None,seed=100123)]*4
    prefix = b"".join(c.compact(x)+b"\n" for x in (
        dict(event="allocation"), dict(event="plan",id="task27/engineering",uses=engineering),
        dict(event="actual",id="task27/engineering",uses=engineering)))
    uses = [dict(role="dev",kind="game",row=None,episode=None,seed=s["seed"]) for s in starts]
    (root/"ledger.jsonl").write_bytes(prefix + b"".join(c.compact(dict(event=e,id="task27/dev",uses=uses))
                                                      + b"\n" for e in ("plan","actual")))
    (dev/"stderr.log").write_text("".join(
        f"av2_controls start {s['seed']} {s['stage']} seat={s['seat']} fog={str(s['fog']).lower()}\n"
        for s in starts))
    (dev/"stdout.log").write_bytes(b"")
    for seed in c.PANEL:
        path = directory / str(seed)
        path.mkdir(exist_ok=True)
        payload = c.compact(dict(seed=seed)) + b"\n"
        (path/"outcomes.jsonl").write_bytes(payload)
        with (dev/"stdout.log").open("ab") as f:
            f.write(payload)
    (root.parent/"build-lab.log").write_bytes(b"release")
    plan = dict(plan=starts, ledger=c.hashlib.sha256(prefix).hexdigest(),
                binary_sha256=build["binary_sha256"],build_log=c.sha(root.parent/"build-lab.log"),
                argv=["/fixture/v2lab","causes","--root",str(root),"--workers","1"],
                source=dict(head=build["repo_commit"],pin=c.PIN,simulator=c.PIN,gitlink=c.PIN,
                            dirty="",simulator_dirty="",cargo_lock=build["cargo_lock_sha256"],
                            simulator_lock=build["civvis_lock_sha256"]))
    (dev/"plan.json").write_bytes(c.compact(plan))
    actual = dict(starts=starts,exit=0,stdout=c.sha(dev/"stdout.log"),stderr=c.sha(dev/"stderr.log"))
    (dev/"observed.json").write_bytes(c.compact(actual))
    return dev


def parallel_fixture(tmp_path):
    root = tmp_path / "attempt"
    build = dict(repo_commit="1"*40, binary_sha256="2"*64, cargo_lock_sha256="3"*64,
                 civvis_lock_sha256="4"*64, profile="release")
    spec = dict(build=build, workers=4)
    run = root / "causes" / c.digest(spec)
    run.mkdir(parents=True)
    (root / "protocol.json").write_bytes(c.compact(dict(initializer=build)))
    (run / "run.json").write_bytes(c.compact(spec))
    dev = receipt_fixture(root, run, build)
    plan = c.read(dev / "plan.json")
    plan["argv"][-1] = "4"
    plan.update(run_sha256=run.name, marker_order="map")
    (dev / "plan.json").write_bytes(c.compact(plan))
    lines = (dev / "stderr.log").read_bytes().splitlines(keepends=True)
    logs = {}
    for i in reversed(range(len(c.PANEL))):  # Workers finish out of order.
        path = run / f"{c.PANEL[i]}.stderr"
        path.write_bytes(b"".join(lines[12*i:12*i+12]))
        logs[path.name] = c.sha(path)
    observed = c.read(dev / "observed.json")
    (dev / "observed.json").write_bytes(c.compact(dict(observed, map_stderr=logs)))
    rows = list(c.lines(root / "ledger.jsonl"))
    ledger = rows[:3]
    for row in rows[3:]:
        for i, seed in enumerate(c.PANEL):
            ledger.append(dict(row, id=f"task27/dev/{run.name}/{seed}", uses=row["uses"][12*i:12*i+12]))
    (root / "ledger.jsonl").write_bytes(b"".join(c.compact(row) + b"\n" for row in ledger))
    return root, run, build, dev


@pytest.mark.parametrize("change", ["missing", "extra", "swapped", "order", "duplicate", "ledger",
                                    "plan", "run", "hash", "merged", "prefix", "init"])
def test_parallel_receipt_checks_each_physical_map_and_reservation(tmp_path, change):
    root, run, build, dev = parallel_fixture(tmp_path)
    receipt = c.constructor_receipt(root, run, build)
    assert receipt["workers"] == 4 and receipt["starts"] == 600
    raw = run / "10000.stderr"
    plan, observed = c.read(dev / "plan.json"), c.read(dev / "observed.json")
    if change == "missing":
        raw.unlink()
    elif change == "extra":
        (run / "10050.stderr").write_bytes(b"")
    elif change == "swapped":
        # The merged bytes still match if we split one map across two logs.
        other = run / "10001.stderr"
        first, rest = other.read_bytes().split(b"\n", 1)
        raw.write_bytes(raw.read_bytes() + first + b"\n")
        other.write_bytes(rest)
    elif change in ("order", "duplicate", "prefix"):
        lines = raw.read_bytes().splitlines(keepends=True)
        if change == "prefix":
            lines[0] = b"quoted " + lines[0]
        else:
            lines[:2] = lines[1::-1] if change == "order" else lines[:1]*2
        raw.write_bytes(b"".join(lines))
        (dev / "stderr.log").write_bytes(b"".join((run / f"{s}.stderr").read_bytes() for s in c.PANEL))
    elif change == "init":
        (root / "protocol.json").write_bytes(c.compact(dict(initializer=dict(build, profile="debug"))))
    elif change == "ledger":
        ledger = root / "ledger.jsonl"
        ledger.write_bytes(ledger.read_bytes().replace(b"/10000\"", b"/10001\"", 1))
    elif change == "plan":
        plan["argv"][-1] = "2"
    elif change == "run":
        plan["run_sha256"] = "f"*64
    elif change == "merged":
        (dev / "stderr.log").write_bytes(b"unbound\n" + (dev / "stderr.log").read_bytes())
    elif change == "hash":
        observed["map_stderr"][raw.name] = "0"*64
    if change != "hash":
        observed["map_stderr"] = {p.name:c.sha(p) for p in run.glob("*.stderr")}
    observed["stderr"] = c.sha(dev / "stderr.log")
    (dev / "observed.json").write_bytes(c.compact(observed))
    (dev / "plan.json").write_bytes(c.compact(plan))
    with pytest.raises(ValueError):
        c.constructor_receipt(root, run, build)


@pytest.mark.parametrize("change", ["empty", "short", "reuse", "log", "stdout", "binary", "exit", "stale"])
def test_constructor_receipt_binds_run_and_physical_starts(tmp_path, change):
    root = tmp_path/"attempt"
    run = root/"causes"/("a"*64)
    run.mkdir(parents=True)
    build = dict(repo_commit="1"*40, binary_sha256="2"*64,cargo_lock_sha256="3"*64,civvis_lock_sha256="4"*64)
    dev = receipt_fixture(root,run,build)
    assert c.constructor_receipt(root,run,build)["starts"] == 600
    ledger = root/"ledger.jsonl"
    if change == "empty":
        ledger.write_bytes(ledger.read_bytes().splitlines(keepends=True)[0])
    elif change == "reuse":
        ledger.write_bytes(ledger.read_bytes().replace(b"task27/dev", b"unrelated"))
    elif change == "short":
        records = list(c.lines(ledger))
        for rec in records[-2:]:
            rec["uses"] = rec["uses"][::3]
        ledger.write_bytes(b"".join(c.compact(rec)+b"\n" for rec in records))
    elif change == "binary":
        build["binary_sha256"] = "0"*64
    elif change == "stale":
        (dev/"plan.json").write_bytes(c.compact(dict(c.read(dev/"plan.json"),ledger="f"*64)))
    else:
        observed = c.read(dev/"observed.json")
        if change == "log":
            p = dev/"stderr.log"
            p.write_bytes(p.read_bytes().replace(b"M-toggle",b"N",1))
            observed["stderr"] = c.sha(p)
        elif change == "stdout":
            (dev/"stdout.log").write_bytes(b"")
            observed["stdout"] = c.sha(dev/"stdout.log")
        else:
            observed["exit"] = 1
        (dev/"observed.json").write_bytes(c.compact(observed))
    with pytest.raises(ValueError):
        c.constructor_receipt(root,run,build)


def test_reference_requires_a_matching_successful_order_prefix():
    action = dict(type="move_to", unit=7, to=[2, 3])
    prefix = dict(field="prefix", before=dict(aligned=1, next=[0, action]), after=dict(log_len=1))
    probe = dict(error=None, raw_rank=None, plus_rank=3, movement=dict(arrived=True))
    gap = dict(status="unlisted", action=action, resources=[
        prefix, dict(field="clone_apply", before=None, after=dict(real=probe, view=probe))])
    terminal = dict(status="terminal", resources=[dict(field="state", before={}, after={})])
    row = dict(variant="F-exact", key=dict(seat=0), ttm_detail=dict(counters={"aligned_orders": 1}))
    assert c.reference_break(row, [gap, terminal]) == ("executable_unlisted", False)
    row["variant"] = "F+-exact"
    assert c.reference_break(row, [gap, terminal])[1]
    prefix["before"]["aligned"] = 0
    assert c.reference_break(row, [gap, terminal]) == ("unknown_post_treatment", True)
    prefix["before"].update(aligned=1, next=[1, action])
    assert c.reference_break(row, [gap, terminal])[1]


def test_shared_partial_move_does_not_explain_a_later_unrelated_log_difference():
    action = dict(type="move_to", unit=7, to=[2, 3])
    prefix = dict(field="prefix", before=dict(aligned=7, next=[0, action]), after=dict(log_len=7))
    probe = dict(error=None, raw_rank=1, plus_rank=3, movement=dict(arrived=False))
    gap = dict(status="partial_move_to", action=action, resources=[
        prefix, dict(field="clone_apply", before=None, after=dict(real=probe, view=probe))])
    entry = dict(field="log_entry", before=[1, dict(type="end_turn")], after=[1, dict(type="fortify",unit=3)])
    difference = dict(status="first_log_difference", resources=[entry])
    terminal = dict(status="terminal", resources=[dict(field="state", before={}, after={})])
    row = dict(variant="F-exact", key=dict(seat=0), ttm_detail=dict(counters={"aligned_orders": 9}))
    events = [gap, difference, terminal]
    assert c.reference_break(row, events) == ("unknown_success_prefix", True)
    assert c.break_witness(row, events) is difference
    prefix["before"]["aligned"] = prefix["after"]["log_len"] = 9
    assert c.reference_break(row, events)[1]
    entry["before"] = [0, action]
    assert c.reference_break(row, events) == ("partial_path", False)
    assert c.break_witness(row, events) is gap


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
             flags=["missing", "declined", "view_unlisted", "real_unlisted"], first=True,
             consequential=False, primary="missing", kind="attack", legacy_covered=False,
             choices=[], tensor_sha256="f"*64, prior=None, local=None, prior_auto=None)
    probe = dict(rank=None, error=None, movement=None)
    e = dict(plan=0, order_offset=0, parent=4, decision=0, index=None, prefix_len=2,
             full_rank=None, source="proposal", origin="reconstructed", refused=None, error=None,
             action=dict(type="attack"), resources=[
                 dict(field="clone_apply", before=None, after=dict(real=probe, view=probe)),
                 dict(field="request", before=None, after=r)])
    c.request_join(e, r, c.fields(e), 2)
    with pytest.raises(ValueError):
        c.request_join(e, r, {"clone_apply": (None, dict(real={}, view={}))}, 2)
    for bad in (dict(ancestors=[]), dict(ancestors=[dict(step=4, parent=5)]),
                dict(links={"birth": dict(step=6)}), dict(root=dict(step=1)), dict(prior=5),
                dict(prior_auto=dict(step=8)), dict(choices=[[1, e["action"], None]], decisions=[])):
        with pytest.raises(ValueError):
            c.request_join(e, dict(r, **bad), c.fields(e), 2)


def synthetic_case():
    """Two retained orders and a tail, with real reader joins and no game calls."""
    state = dict(game="fnv1a64:"+"a"*16, log="fnv1a64:"+"b"*16, log_len=2,
                 visible="1"*64, notes="2"*64, without_notes="3"*64, fog_memory="4"*64)
    row = dict(key=dict(seat=0), coverage=dict(
        requested={"move_to":1, "found_city":1, "end_turn":1},
        covered={"move_to":1, "found_city":1}, refusals=[], produce={}, decisions=2,
        turns=1, capture_fallbacks=0, move_to_progress=1),
        native_detail=dict(counters={"successful_orders":2}),
        ttm_detail=dict(replans=0, branching=[[3,2]], counters={
            "attribution_diagnostics":2, "aligned_orders":2, "successful_orders":2,
            "requested":3, "exact_applied":1, "skipped_exact":2, "effect":1, "turns":1,
            "applied_kind.found_city":1, "expansion_arrivals":1, "expansion_requests":1,
            "expansion_steps":1, "pre_advance_arrivals":1, "four_checks":2, "post_treatment":2,
            "first_game.unlisted":1, "first_turn.unlisted":1,
        }))
    counts = row["ttm_detail"]["counters"]
    events = []
    def resource(name, after, before=None):
        return dict(field=name, before=before, after=after)
    for i, (action, primary, flags) in enumerate([
        (dict(type="move_to", unit=3, to=[5,9]), "unlisted",
         ["view_unlisted","real_unlisted","expansion","substituted"]),
        (dict(type="found_city", unit=3), "exact", ["post_treatment","prior_divergence"]),
        (dict(type="end_turn"), "advanced", ["declined","prior_divergence","post_treatment","unknown_consequence"])
    ]):
        kind = action["type"]
        first, advanced = i == 0, i == 2
        flags = flags + [primary]
        for label in ["primary."+primary, f"kind.{kind}.{primary}", *("flag."+f for f in flags)]:
            counts[label] = counts.get(label, 0) + 1
        root = dict(step=i+1, turn=1, action=action, root=i+1, parent=None, primary=primary,
                    kind=kind, offset=i, decision=i, executed=i == 1, known=True, inputs={})
        choice = dict(action, type="move") if first else action
        r = dict(root=root, step=i+1, kind=kind, primary=primary, flags=flags, first=first,
                 turn_first=first, consequential=False, links={}, ancestors=[], aligned_prefix=not advanced,
                 choices=[] if advanced else [[1,choice,None]], decisions=[] if advanced else [[i+1,i,3]],
                 prior=None if first else 1, local=None if first else 1, prior_auto=None,
                 reconstructed=True, legacy_covered=not advanced, pre_advance_arrival=first,
                 tensor_sha256=None if advanced else "1"*64)
        resources = [resource("request", r), resource("state",state,state)]
        if primary == "exact":
            economy = dict(gold=25., faith=0., government=None, cards=[], strategic={},
                           routes=1, titles=0, war=[], trade_routes=[dict(origin=42, dest=43)])
            for label in ("prerequisites", "projected_effect", "actual_effect"):
                resources.append(resource(label, deepcopy(economy), deepcopy(economy)))
        if not advanced:
            movement = dict(moved=True,advanced=True,arrived=True,to=[5,9],**{"from":[4,9]})
            probe = dict(rank=None if first else 3, error=None, movement=movement if first else None)
            resources.append(resource("clone_apply",dict(real=probe,view=probe)))
        if first:
            options = dict(count=3, prefix="a"*64, orders_left=63)
            resources += [resource("survival",dict(consequential=False, options=False, material=False,
                                                  termination=False, automatic_end=None)),
                          resource("projected_vs_actual",state,state), resource("reachable",options,options)]
        events.append(dict(status="request", seat=0, turn=1, plan=0, decision=i, action=action, order_offset=i,
                           source="proposal" if advanced else "learner_attempt",
                           origin="reconstructed" if advanced else "observed", parent=None, error=None,
                           index=None if advanced else 1, full_rank=1 if i==1 else None,
                           prefix_len=0 if advanced else 3, refused=None if advanced else False, resources=resources))
    events.extend([dict(status="unknown_counterfactual", before=state, after=state, parent=None,
                        resources=[resource("state",state,state)]),
                   dict(status="terminal", resources=[resource("first",None,1),
                       resource("aligned",2), resource("state",state,state)])])
    return row,events


def cutoff_case():
    row, events = synthetic_case()
    counts = row["ttm_detail"]["counters"]
    counts["automatic.auto_single"] = 1
    del counts["flag.unknown_consequence"]
    tail = events[2]
    data = c.fields(tail)
    request = data["request"][1]
    request["step"] = request["root"]["root"] = request["root"]["step"] = 4
    request["aligned_prefix"] = True
    request["flags"].remove("unknown_consequence")
    request["prior_auto"] = dict(action={"type":"end_turn"},source="auto_single",step=3,turn=1,error=None)
    before = data["state"][0]
    after = dict(before,game="fnv1a64:"+"2"*16,log_len=3)
    auto = dict(status="auto_single",action={"type":"end_turn"},turn=1,seat=0,error=None,resources=[
        dict(field="step",before=None,after=3), dict(field="state",before=before,after=after)])
    events.insert(2, auto)
    tail["resources"].extend([
        dict(field="projected_vs_actual",before=deepcopy(after),after=deepcopy(after)),
        dict(field="survival",before=None,after=dict(material=False,options=False,termination=False,
                                                      consequential=False,automatic_end=3))])
    return row, events


def test_automatic_end_comparison_cannot_use_a_later_opponent_boundary():
    row, events = cutoff_case()
    assert c.inspect_m(row,events)["consequential"] is None
    comparison = c.fields(events[3])["projected_vs_actual"]
    for fingerprint in comparison:
        fingerprint.update(game="fnv1a64:"+"e"*16, log_len=12)
    with pytest.raises(ValueError,match="automatic"):
        c.inspect_m(row,events)


def test_cap_effect_is_supported_even_without_a_new_learner_decision():
    row, events = cutoff_case()
    tail = events[3]
    tail["action"] = dict(type="fortify",unit=66)
    data = c.fields(tail)
    r = data["request"][1]
    r["root"].update(action=tail["action"],kind="fortify")
    r.update(kind="fortify",consequential=True)
    data["survival"][1].update(material=True,consequential=True)
    data["projected_vs_actual"][0].update(game="fnv1a64:"+"d"*16)
    events[-1]["resources"][0]["after"] = 4
    requested = row["coverage"]["requested"]
    requested["fortify"] = requested.pop("end_turn")
    counts = row["ttm_detail"]["counters"]
    counts["kind.fortify.advanced"] = counts.pop("kind.end_turn.advanced")
    counts["consequential_game.advanced"] = 1
    counts["consequential_turn.advanced"] = 1
    assert c.inspect_m(row,events)["consequential"] == 4


@pytest.mark.parametrize("damage", ["lost", "missing", "unknown", "earlier", "later",
                                    "projected_start", "actual_start", "extra_assignment"])
def test_exact_effect_requires_a_reconstructed_consistent_economy(damage):
    row, events = synthetic_case()
    assert c.inspect_m(row, events)["first"] == 1
    counts = row["ttm_detail"]["counters"]
    found = events[1]
    data = c.fields(found)
    if damage == "lost":
        for e in events[1:3]:
            r = c.fields(e)["request"][1]
            r["reconstructed"] = r["root"]["known"] = False
            r["flags"].append("unknown_prefix")
            counts["flag.unknown_prefix"] = counts.get("flag.unknown_prefix", 0) + 1
        found["resources"][:] = [f for f in found["resources"]
                                 if f["field"] not in ("prerequisites", "projected_effect")]
    elif damage == "missing":
        found["resources"][:] = [f for f in found["resources"] if f["field"] != "actual_effect"]
    elif damage == "unknown":
        for label in ("prerequisites", "projected_effect", "actual_effect"):
            for panel in data[label]:
                panel.clear()
    elif damage == "earlier":
        for panel in (data["prerequisites"][0], data["projected_effect"][0]):
            panel["gold"] += 1
    elif damage == "later":
        data["projected_effect"][1]["trade_routes"][0]["dest"] = 44
    elif damage == "extra_assignment":
        data["actual_effect"][1]["assigned_cities"] = [42]
    else:
        data["prerequisites"][int(damage == "actual_start")]["gold"] += 1
    with pytest.raises(ValueError, match="exact effect"):
        c.inspect_m(row, events)


@pytest.mark.parametrize("mutation", [
    "decision", "producer", "probe", "origin", "seat", "refused", "typed", "step", "lower_bound",
    "survival", "options", "last_error", "reachability", "plan_local", "cutoff",
])
def test_retained_steps_do_not_contradict_one_another_or_their_totals(mutation):
    row, events = synthetic_case()
    assert c.inspect_m(row, events)["first"] == 1
    counts = row["ttm_detail"]["counters"]
    move, found, end = events[:3]
    data = c.fields(move)
    r = data["request"][1]
    p = c.fields(found)["request"][1]
    if mutation == "decision":
        found["decision"] = p["root"]["decision"] = p["decisions"][0][1] = 0
    if mutation == "producer":
        bad = dict(r["root"], action=dict(type="buy", currency="faith"),kind="buy")
        p.update(links=dict(birth=bad), root=bad, ancestors=[bad])
        found["parent"] = 1
    if mutation == "probe":
        data["clone_apply"][1]["real"] = {}
    if mutation == "origin":
        end["origin"] = "observed"
    if mutation == "seat":
        found["seat"] = 1
    if mutation == "refused":
        move["refused"] = True
    if mutation == "typed":
        move["action"]["type"] = "attack"
    if mutation == "step":
        p["choices"][0][0] = 2
    if mutation == "lower_bound":
        counts["flag.prior_divergence"] = 1
    if mutation == "survival":
        data["survival"][1]["consequential"] = r["consequential"] = True
        counts["consequential_game.unlisted"] = 1
        events[-1]["resources"][0]["after"] = 1
    if mutation == "options":
        data["reachable"][1]["orders_left"] = 64
        move["resources"][-1]["before"] = dict(data["reachable"][1],orders_left=63)
    if mutation == "last_error":
        move["error"] = "false refusal"
    if mutation == "reachability":
        move["resources"].pop()
    if mutation == "plan_local":
        p["local"] = None
    if mutation == "cutoff":
        data["survival"][1]["automatic_end"] = 15
    with pytest.raises(ValueError):
        c.inspect_m(row, events)


def test_historical_numerator_excludes_ended_past_k_and_refused_melee():
    fog = c.Counter({"attack.missed": 687, "attack.unowned": 677, "attack.absent": 686,
                     "attack.absent_unowned": 676})
    assert c.hypothesis(fog)["matches"] is None
    fog.update({"attribution_diagnostics": 2, "attack.historical_missing": 675,
                "attack.overflow_unowned": 1, "attack.cutoff_unowned": 2})
    assert not c.hypothesis(fog)["matches"]
    assert c.hypothesis(fog)["observed"] == [675, 687]
    fog.update({"attack.historical_missing": 2, "attack.unowned": 2, "attack.absent_unowned": 2})
    assert c.hypothesis(fog)["matches"]


def test_historical_difference_cannot_replace_other_with_an_ended_turn():
    control = c.historical_m()[10016, 0, "fog"]
    assert control["melee"] == dict(requested=10, covered=9, missed=1, unit_missing=0, no_moves=0, other=1)
    row = dict(coverage=dict(requested={"attack":10}, covered={"attack":9}),
               ttm_detail=dict(counters={"attack.missed":1, "attack.advanced":1}))
    assert c.historical_difference(row, control["M"], control) == {
        "ended":dict(expected=0, observed=1), "other":dict(expected=1, observed=0)}
    # Without the retained request, the remaining owned miss has no known reason.
    del row["ttm_detail"]["counters"]["attack.advanced"]
    with pytest.raises(ValueError, match="melee"):
        c.historical_difference(row, control["M"], control)


def test_frozen_comparison_includes_all_coverage_fields():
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


def test_per_case_baseline_is_pinned_and_complete(tmp_path):
    controls = c.historical_m()
    assert list(controls) == [c.case(k) for k in c.keys(fog_only=True)]
    assert sum(r["melee"]["unit_missing"] for r in controls.values()) == 677
    assert sum(r["melee"]["missed"] for r in controls.values()) == 687
    path = tmp_path/"changed.json"
    path.write_bytes(c.HISTORICAL_M.read_bytes()+b" ")
    with pytest.raises(ValueError, match="historical M"):
        c.historical_m(path)


@pytest.mark.parametrize("drift,expected", [("reference",1),("offsets",2),("log",1),("game",1),
                                            ("ended",1),("past_k",1),("no_moves",1),("refused",1),("none",0)])
def test_synthetic_matrix_routes_blockers_and_never_overwrites(tmp_path, monkeypatch, drift, expected):
    # Stub only the verified input joins. Exercise serialization and publication
    # over the full key shape without access to any game, CLI or campaign.
    root = tmp_path / "attempt"
    dest = root / "causes"
    (dest / ("1"*64)).mkdir(parents=True)
    (root / "protocol.json").write_bytes(c.compact(dict(initializer={"rules_fingerprint":"test"})))
    binding = {"split.json":"a"*64}
    (root / c.BINDING).write_bytes(c.compact(binding))
    frozen, refs, endpoints, rows = {}, {}, {}, []
    controls = c.historical_m()
    reasons = {}
    for key in c.keys():
        k = c.case(key)
        row = sample()
        row.update(key=key, native={}, ttm={})
        row["ttm_detail"].update(overflows=0, caps=0)
        frozen[k] = row
        endpoints[k] = {"N":{}}
        refs[k] = {v:dict(blocking=False, mechanism="identical", first=None) for v in c.VARIANTS}
        terminal = {}
        if key["fog_honest"]:
            counts = controls[k]["melee"]
            row["coverage"]["requested"]["attack"] = counts["requested"]
            row["coverage"]["covered"]["attack"] = counts["covered"]
            observed = reasons[k] = Counter({name:counts[name] for name in ("unit_missing","no_moves","other")})
            if drift == "offsets":
                delta = {(10009,1,"fog"):1,(10011,0,"fog"):-1}.get(k,0)
                observed["unit_missing"] += delta
                observed["other"] -= delta
            if drift in ("ended","past_k","no_moves","refused") and k == (10016,0,"fog"):
                observed["other"] -= 1
                observed[drift] += 1
            row["ttm_detail"]["counters"].update({"attack.historical_missing":observed["unit_missing"],
                "attack.advanced":observed["ended"], "attack.refusal":observed["refused"], "attack.missed":counts["missed"]})
            terminal = dict(controls[k]["M"])
            if drift in ("game","log") and k == (10000,0,"fog"):
                terminal[drift] = "fnv1a64:"+"0"*16
        rows.append((row, [dict(after=terminal, status="terminal")]))
    if drift == "reference":
        refs[next(iter(refs))]["E0"].update(blocking=True, mechanism="unknown_boundary")
    monkeypatch.setattr(c, "_read_evidence", lambda root: (binding.copy(), frozen, refs, endpoints))
    build = dict(rules_fingerprint="test",repo_commit="1"*40, binary_sha256="2"*64,
                 cargo_lock_sha256="3"*64,civvis_lock_sha256="4"*64)
    receipt_fixture(root, dest/("1"*64),build)
    monkeypatch.setattr(c, "run_spec", lambda *a, **kw: dict(build=build))
    monkeypatch.setattr(c, "shards", lambda path: iter(rows))
    monkeypatch.setattr(c, "common", lambda *a: {})
    monkeypatch.setattr(c, "inspect_m", lambda row, events: dict(
        gate="unknown", melee=reasons.get(c.case(row["key"]), Counter()), **c.compare_branch({}, False)))
    if drift == "none":
        # A partial staged write must fail before any report can be published.
        with monkeypatch.context() as patch:
            render = c._render
            patch.setattr(c, "_render", lambda root, write: render(root, lambda buf: write(buf[:-1])))
            with pytest.raises(ValueError, match="incomplete staged chains"):
                c.report(root)
        assert not any((dest / name).exists() for name in c.OUTPUTS)
    result = c.report(root)
    assert (result["reference_gate"] == "HOLD") == (drift == "reference")
    assert result["blockers"] == expected
    assert result["hypothesis"]["aggregate_matches"] is True
    assert result["hypothesis"]["matches"] == (drift in ("reference","none"))
    matrix = c.read(dest / "matrix.json")
    assert matrix["historical_controls_sha256"] == c.sha(c.HISTORICAL_M)
    assert len(matrix["historical_blockers"]) == (0 if drift == "reference" else expected)
    if drift == "offsets":
        assert [r["key"]["seed"] for r in matrix["historical_blockers"]] == [10009,10011]
    if drift in ("log","game"):
        assert list(matrix["historical_blockers"][0]["differences"]) == [drift]
    if drift in ("ended","past_k","no_moves","refused"):
        blocker, = matrix["historical_blockers"]
        assert c.case(blocker["key"]) == (10016,0,"fog")
        assert blocker["differences"] == {drift:dict(expected=0, observed=1), "other":dict(expected=1, observed=0)}
    assert matrix["constructor_receipt"]["starts"] == 600
    for mode in matrix["modes"].values():
        assert mode["next_order_unavailable.unknown"] == 100
        assert mode["next_order_unchanged.unknown"] == 0
    assert "0 / 0 / 100" in (dest / "report.md").read_text()
    assert matrix["acceptance"] == matrix["confirmation"] == "HOLD"
    assert matrix["integrity"] == "verified" and matrix["diagnostics"] == "complete"
    assert matrix["modes"]["fog"]["requested"] == 500
    assert matrix["chains_sha256"] == c.sha(dest / "chains.jsonl")
    c.check_keys(list(c.lines(dest / "chains.jsonl")), c.keys())
    assert all("melee" not in chain["comparison"] for chain in c.lines(dest / "chains.jsonl"))
    assert ("unknown_boundary" in (dest / "report.md").read_text()) == (drift == "reference")
    with pytest.raises(ValueError):
        c.report(root)

    # A closed campaign is sealed. Neither a witness lookup nor an audit
    # may create a temporary file or silently replace a published result.
    (root / "reference").mkdir()
    (root / "reference/first.jsonl").write_bytes(b"")
    before = {name:c.sha(dest / name) for name in c.OUTPUTS}
    monkeypatch.setattr(c, "TemporaryDirectory", lambda **kw: pytest.fail("staged a read-only audit"))
    key = c.case(rows[-1][0]["key"])
    assert c.case(c.report(root, key)["key"]) == key
    seen = []
    assert c.verify_report(root, observe=lambda row, chain: seen.append((row["key"], chain["key"]))) == result
    assert seen == [(key, key) for key in c.keys()]
    assert {name:c.sha(dest / name) for name in c.OUTPUTS} == before
    if drift == "none":
        for name in c.OUTPUTS:
            path = dest / name
            original = path.read_bytes()
            path.write_bytes(original + b"\n")
            with pytest.raises(ValueError, match=name):
                c.verify_report(root)
            assert path.read_bytes() == original + b"\n"
            path.write_bytes(original)
        path = dest / "chains.jsonl"
        path.write_bytes(path.read_bytes()[1:])
        with pytest.raises(ValueError, match="chains.jsonl"):
            c.verify_report(root)


def test_intervention_reports_log_only_changes_and_absent_comparisons_separately():
    a = dict(game="a", log="a", log_len=1, fog_memory="f", without_notes="v")
    b = dict(a, log="other", notes="other")
    order = dict(turn=1, seat=0, log_index=0, source="learner", action=dict(type="end_turn"))
    turn = dict(turn=2, seat=0, terminal=False, source="ai_log")
    data = dict(state=(a, b), summary=({}, {}), next_order=(dict(order, state=a), dict(order, state=b)),
                next_turn=(dict(turn, state=a), dict(turn, state=b)))
    diff = c.compare_branch(data, True)
    assert diff["terminal_log_changed"] and diff["next_order_changed"]
    assert not diff["terminal_board_changed"] and not diff["next_turn_board_changed"]
    assert not diff["next_order_board_changed"] and not diff["terminal_changed"]
    b["fog_memory"] = "changed"
    assert c.compare_branch(data, True)["next_turn_board_changed"]
    assert all(v is None for v in c.compare_branch({}, False).values())


def reference_panel():
    records = {}
    for key in c.keys():
        k = c.case(key)
        records[k] = {
            v:dict(mechanism="script_identity" if v=="E0" else "identical",
                   run_sha256="1"*64, blocking=False, first=None)
            for v in c.VARIANTS
        }
    return records


@pytest.mark.parametrize(("variant","reason"), [
    ("E0","N_U_drift"), ("E0","script_drift"), ("E0","unknown_boundary"),
    ("F+-exact","unknown_success_prefix")
])
def test_blocked_reference_cannot_bind_or_schedule_even_with_a_matching_receipt(
        tmp_path, monkeypatch, capsys, variant, reason):
    refs = reference_panel()
    key = list(c.keys())[-1]
    item = refs[c.case(key)][variant]
    item.update(blocking=True, mechanism=reason, first=dict(sequence=17, status="terminal"))
    binding = {"protocol.json":"2"*64}
    monkeypatch.setattr(c, "_read_evidence", lambda root:(binding.copy(), {}, refs, {}))
    monkeypatch.setattr(sys, "argv", ["causes", "--root", str(tmp_path), "--reference-check"])
    with pytest.raises(SystemExit) as failed:
        c.main()
    assert failed.value.code == 2
    report = json.loads(capsys.readouterr().out)
    assert report["cases"] == 1800 and report["ready"] is False
    assert report["blockers"] == [dict(key=key, variant=variant, reason=reason,
        run_sha256=item["run_sha256"], first=item["first"])]
    with pytest.raises(ValueError,match=reason):
        c.bind(tmp_path)
    assert not list(tmp_path.iterdir())
    # An existing matching receipt is not a substitute for a fresh check.
    (tmp_path/c.BINDING).write_bytes(c.compact(binding))
    with pytest.raises(ValueError,match=reason):
        c.evidence(tmp_path)  # guard27.check_ready uses this before reserve()
    monkeypatch.setattr(sys, "argv", ["causes", "--root", str(tmp_path), "--schedule"])
    with pytest.raises(ValueError,match=reason):
        c.main()
    assert not capsys.readouterr().out


def test_reference_preflight_allows_explained_differences_without_changing_inputs(tmp_path, monkeypatch):
    refs = reference_panel()
    refs[next(iter(refs))]["F-exact"].update(mechanism="executable_unlisted")
    binding = {"protocol.json":"2"*64}
    monkeypatch.setattr(c, "_read_evidence", lambda root:(binding.copy(), {}, refs, {}))
    assert c.bind(tmp_path) == c.sha(tmp_path/c.BINDING)
    assert c.read(tmp_path/c.BINDING) == binding
    assert c.reference_check(refs)["ready"] is True
    del refs[next(iter(refs))]["E0"]
    with pytest.raises(ValueError, match="incomplete"):
        c.evidence(tmp_path)


def test_control_drift_records_endpoints_and_preserves_the_script_error():
    native = dict(game="g", log="l", log_len=3, fog_memory="f", without_notes="w", notes="n")
    arms = dict(N=native, U=dict(native, notes="other"))
    script = dict(mechanism="script_drift", blocking=True, first={"sequence":10})
    c.check_control_identity(script, arms)
    assert script["mechanism"] == "script_drift"
    arms["U"]["fog_memory"] = "changed"
    c.check_control_identity(script, arms)
    assert script["blocking"] and script["mechanism"] == "N_U_drift"
    assert script["first"] == dict(status="control_terminal", **arms, script="script_drift",
                                    script_first={"sequence":10})


def two_attacks():
    """Same currency and same miss label, two distinct projected births."""
    row, events = synthetic_case()
    counts = row["ttm_detail"]["counters"]
    counts.update({"attack.missed":2, "attack.absent":2, "attack.absent_unowned":2,
                   "attack.historical_missing":2, "attack.unowned":2, "attack.missing":2,
                   "attack.post_treatment":2, "attack.birth.buy":2, "attack.miss_birth.buy":2,
                   "kind.attack.missing":2, "invalidated_producers":2, "flag.missing":2,
                   "flag.declined":3, "flag.prior_divergence":4, "flag.post_treatment":4,
                   "flag.unknown_consequence":3})
    row["coverage"]["requested"]["attack"] = 2
    # The first synthetic turn already ended. Both purchases and their
    # consumers belong to the following teacher plan, starting at step 4.
    row["coverage"]["turns"] = counts["turns"] = 2
    for actor, step in [(42,4), (43,6)]:
        attack = deepcopy(events[2])
        act = dict(type="attack",unit=actor,target=[5,10])
        producer = dict(step=step,kind="buy",action=dict(type="buy", city=1,unit="warrior",currency="faith"),
                        parent=None, root=step, turn=2, executed=False)
        r = c.fields(attack)["request"][1]
        r.update(step=step+1,kind="attack",primary="missing",links={"birth":producer},
                 root=producer, ancestors=[producer], local=4, flags=["missing","declined","post_treatment",
                 "prior_divergence","unknown_consequence"])
        target = dict(pos=[5,10], city=None, units=[[50,1]], visible=True, defense=None,
                      targetable_defense=False, blocked_by_defense=False,
                      targetable_units=[50], blocking_units=[], war={"1": True})
        attack["captures"] = [dict(field=name, before=deepcopy(target), after=deepcopy(target))
                              for name in ("target", "projected_target")]
        attack["resources"].extend(dict(field=name, before={"war":[[0,1]]}, after={"war":[[0,1]]})
                                   for name in ("prerequisites", "projected_effect", "actual_effect"))
        attack.update(plan=1, turn=2, order_offset=step-3,action=act,parent=step,prefix_len=3,units=[
            dict(field="actor",before=None,after=None),
            dict(field="birth",before=dict(step=step,owner=0,kind="warrior",pos=[3,5]),after=None),
            dict(field="birth_source",before=producer,after=None)])
        events.insert(-2, attack)
    return row, events, Counter(counts)


def test_each_melee_order_and_each_distinct_invalidated_producer_has_a_witness():
    row, events, counts = two_attacks()
    assert c.check_samples(row, events, counts) == Counter(unit_missing=2)
    for offset in (3,4):
        with pytest.raises(ValueError,match="missing melee"):
            c.check_samples(row, events[:offset]+events[offset+1:], counts)
    with pytest.raises(ValueError,match="invalidated producers"):
        c.check_samples(row, events, counts + Counter(invalidated_producers=1))


@pytest.mark.parametrize("field", ["target", "projected_target"])
@pytest.mark.parametrize("damage", ["omit", "before", "after", "visible", "coordinate_type"])
def test_retained_strikes_bind_both_boards_to_the_requested_tile(field, damage):
    row, events, counts = two_attacks()
    e = events[3]
    item = next(x for x in e["captures"] if x["field"] == field)
    if damage == "omit":
        e["captures"].remove(item)
    elif damage == "visible":
        item["after"]["visible"] = 1
    elif damage == "coordinate_type":
        item["before"]["pos"][0] = 5.0
    else:
        item[damage]["pos"][0] += 1
    with pytest.raises(ValueError, match="strike"):
        c.check_samples(row, events, counts)


@pytest.mark.parametrize("name", ["targetable_defense", "blocked_by_defense", "blocking_units", "war"])
@pytest.mark.parametrize("field,sides", [
    ("target", ("before", "after")), ("projected_target", ("before",)), ("projected_target", ("after",)),
])
def test_live_strike_requires_each_witness_field_on_both_boards(name, field, sides):
    row, events, counts = two_attacks()
    record = next(x for x in events[3]["captures"] if x["field"] == field)
    # Keep the skipped board frozen so the equality check can't catch the omission.
    for side in sides:
        del record[side][name]
    with pytest.raises(ValueError, match="strike"):
        c.check_samples(row, events, counts)


def test_skipped_attack_cannot_remove_a_real_defender():
    row, events, counts = two_attacks()
    e = events[3]
    # Projection can kill the defender. The real board did not apply this attack.
    c.fields(e, "captures")["projected_target"][1].update(units=[], targetable_units=[], war={})
    assert c.check_samples(row, events, counts) == Counter(unit_missing=2)
    c.fields(e, "captures")["target"][1].update(units=[], targetable_units=[], war={})
    with pytest.raises(ValueError, match="strike"):
        c.check_samples(row, events, counts)


@pytest.mark.parametrize("damage", ["vacant", "treaty"])
def test_sampled_attack_checks_executable_prerequisites_even_when_skipped(damage):
    row, events, counts = two_attacks()
    e = events[3]
    if damage == "vacant":
        # No unit, city, district or competing physical difference. Both
        # sides now agree but a successful projected attack is impossible.
        for left, right in c.fields(e, "captures").values():
            for snapshot in (left, right):
                snapshot.update(units=[], targetable_units=[], war={})
        c.fields(e)["request"][1]["flags"].append("missing_target")
    else:
        c.fields(e)["prerequisites"][0]["war"] = []
    with pytest.raises(ValueError, match="strike (success without|detached hostility)"):
        c.check_samples(row, events, counts)


@pytest.mark.parametrize("name", ["kind.attack.missing", "applied_kind.attack", "refused_kind.attack"])
def test_retained_melee_dispositions_are_exact_not_sample_lower_bounds(name):
    row, events, counts = two_attacks()
    counts[name] += 1
    with pytest.raises(ValueError, match="melee"):
        c.check_samples(row, events, counts)


def test_no_unobserved_melee_refusals_in_coverage():
    row, events, counts = two_attacks()
    row["coverage"]["refusals"].append([1, events[3]["action"]])
    with pytest.raises(ValueError, match="melee"):
        c.check_samples(row, events, counts)


@pytest.mark.parametrize("field",["actor","step","ownership","cutoff","detached","birth_count"])
def test_melee_witness_does_not_trust_ownership_or_birth_labels(field):
    row, events, counts = two_attacks()
    e = events[4]
    actor, birth, source = e["units"]
    if field == "actor":
        actor["before"] = {"id":42,"owner":1}
    elif field == "step":
        birth["before"]["step"] += 1
    elif field == "ownership":
        actor["before"] = {"id":43,"owner":0}
    elif field == "cutoff":
        c.fields(e)["request"][1]["flags"].append("cutoff_unowned")
        counts["flag.cutoff_unowned"] = counts["attack.cutoff_unowned"] = 1
    elif field == "detached":
        source["before"] = dict(source["before"], kind="produce")
    elif field == "birth_count":
        counts["attack.birth.buy"] += 1
    with pytest.raises(ValueError):
        c.check_samples(row, events, counts)


def test_only_the_actor_at_cutoff_contributes_to_advanced_attack_diagnostics():
    row, events, _ = two_attacks()
    e = events[3]
    e["prefix_len"] = 0
    r = c.fields(e)["request"][1]
    for actor in (None, {"id":42,"owner":1}, {"id":42,"owner":0}):
        e["units"][0].update(before=actor, after=actor)
        unowned = actor is None or actor["owner"] != 0
        flags = {"advanced", "declined"}
        if unowned:
            flags.add("cutoff_unowned")
        tally = Counter()
        assert c.melee_witness(e, r, flags, tally)[1] == "ended"
        assert tally["attack.advanced"] == tally["attack.missed"] == 1
        assert tally["attack.cutoff_unowned"] == int(unowned)
        assert tally["attack.unowned"] == tally["attack.historical_missing"] == 0
    assert row["key"]["seat"] == e["seat"] == 0


def melee_request(owner, moves=None, *, rank=None, refuse=False):
    action = dict(type="attack", unit=42, target=[5,10])
    actor = None if owner is None else dict(id=42, owner=owner, moves_left=moves)
    attempted = rank is not None and rank < 512
    error = "rejected" if refuse else None
    flags = set()
    if owner != 0:
        flags.add("missing" if owner is None else "wrong_owner")
    if not attempted:
        flags.add("declined")
        if rank is not None:
            flags.add("overflow")
    elif refuse:
        flags.add("refusal")
    else:
        flags.add("exact")
    e = dict(seat=0, action=action, prefix_len=512, full_rank=rank, index=rank if attempted else None,
             refused=refuse if attempted else None, error=error, units=[
                 dict(field="actor", before=actor, after=actor),
                 dict(field="birth", before=None, after=None),
                 dict(field="birth_source", before=None, after=None)])
    r = dict(step=1, reconstructed=True, legacy_covered=attempted and not refuse,
             choices=[[rank, action, error]] if attempted else [])
    return e, r, flags


@pytest.mark.parametrize("owner,moves,rank,refuse,reason", [
    (0, 1, 511, False, None), (None, None, 0, True, "refused"), (1, None, 0, True, "refused"),
    (None, None, 512, False, "past_k"), (0, 0, 700, False, "past_k"),
    (None, None, None, False, "unit_missing"), (1, 0, None, False, "unit_missing"),
    (0, 0.0, None, False, "no_moves"), (0, -0.5, None, False, "no_moves"),
    (0, 0.25, None, False, "other"),
])
def test_melee_witness_uses_task24_precedence(owner, moves, rank, refuse, reason):
    e, r, flags = melee_request(owner, moves, rank=rank, refuse=refuse)
    tally = Counter()
    assert c.melee_witness(e, r, flags, tally)[1] == reason
    assert tally["attack.missed"] == int(reason is not None)
    assert tally["attack.historical_missing"] == int(reason == "unit_missing")
    assert tally["attack.unowned"] == int(owner != 0)
    assert tally["attack.absent_unowned"] == int(owner != 0 and not refuse)
    assert tally["attack.overflow_unowned"] == int(owner != 0 and reason == "past_k")
    assert tally["attack.refusal"] == int(refuse)


def test_mixed_melee_history_keeps_overlapping_ownership_diagnostics_separate():
    cases = [melee_request(1, rank=0, refuse=True), melee_request(None, rank=512),
             melee_request(0, 1, rank=512), melee_request(1), melee_request(0, 0), melee_request(0, 1)]
    tail, r, _ = melee_request(None)
    tail["prefix_len"] = 0
    cases.append((tail, r, {"advanced", "declined", "cutoff_unowned"}))
    tally, reasons = Counter(), Counter()
    for event, request, flags in cases:
        _, reason = c.melee_witness(event, request, flags, tally)
        reasons[reason] += 1
    row = dict(coverage=dict(requested={"attack":7}, covered={}), ttm_detail=dict(counters=tally))
    terminal = dict(game="g", log="l")
    control = dict(M=terminal, melee=dict(requested=7, covered=0, missed=7, ended=1, past_k=2,
                                         refused=1, unit_missing=1, no_moves=1, other=1))
    assert tally["attack.unowned"] == 3
    assert tally["attack.absent_unowned"] == 2
    assert tally["attack.cutoff_unowned"] == 1
    assert not c.historical_difference(row, terminal, control, reasons)
    with pytest.raises(ValueError, match="melee"):
        c.historical_difference(row, terminal, control, reasons + Counter(unit_missing=1))


def test_melee_collision_uses_known_births_without_inferring_a_lost_prefix():
    e, r, flags = melee_request(0, 1)
    r.update(step=2, aligned_prefix=False, links={})
    e["units"][1]["after"] = dict(step=1, owner=0, kind="warrior", pos=[3,5])
    e["units"][2]["after"] = dict(step=1, source="opponent_batch")
    with pytest.raises(ValueError, match="collision"):
        c.melee_witness(e, r, flags, Counter())
    assert c.melee_witness(e, r, flags | {"id_collision"}, Counter())[1] == "other"
    r["reconstructed"] = False
    assert c.melee_witness(e, r, flags, Counter())[1] == "other"
    e["units"][0].update(before=None, after=None)
    with pytest.raises(ValueError, match="melee"):
        c.melee_witness(e, r, flags | {"missing"}, Counter())


@pytest.mark.parametrize("moves", [None, False, "0", float("nan"), float("inf")])
def test_owned_residual_needs_observed_movement(moves):
    e, r, flags = melee_request(0, moves)
    if moves is None:
        del e["units"][0]["before"]["moves_left"]
    with pytest.raises(ValueError, match="melee"):
        c.melee_witness(e, r, flags, Counter())


@pytest.mark.parametrize("damage", ["missing", "wrong_owner", "hidden_rank", "false_overflow",
                                     "unflagged_overflow", "short_prefix", "no_rank", "bool_rank",
                                     "no_actor", "false_refusal", "changed_actor", "false_collision"])
def test_melee_cannot_claim_an_unowned_success_or_change_menu_membership(damage):
    if damage in ("missing","wrong_owner"):
        e, r, flags = melee_request(None if damage == "missing" else 1, 1, rank=0)
    else:
        e, r, flags = melee_request(0, 1)
        if damage == "hidden_rank":
            e["full_rank"] = 511
        if damage == "false_overflow":
            flags.add("overflow")
        if damage == "unflagged_overflow":
            e["full_rank"] = 512
        if damage == "short_prefix":
            e.update(prefix_len=3, full_rank=512)
            flags.add("overflow")
        if damage == "no_rank":
            del e["full_rank"]
        if damage == "bool_rank":
            e["full_rank"] = False
        if damage == "no_actor":
            del e["units"][0]["before"]
        if damage == "false_refusal":
            flags.add("refusal")
        if damage == "changed_actor":
            e["units"][0]["after"] = None
        if damage == "false_collision":
            flags.add("id_collision")
    with pytest.raises(ValueError, match="melee"):
        c.melee_witness(e, r, flags, Counter())


def branch_fixture(*, permitted=False):
    """M skips Buy. The toggle refuses it, then auto-ends before the next decision."""
    def state(n):
        return dict(game=f"fnv1a64:{n:016x}", log=f"fnv1a64:{n:016x}", log_len=n,
                    visible="1"*64, notes="2"*64, without_notes="3"*64, fog_memory="4"*64)

    def changes(**pairs):
        return [dict(field=name, before=a, after=b) for name, (a, b) in pairs.items()]

    purchase, end = dict(type="buy", unit="warrior"), dict(type="end_turn")
    prefix = dict(step=5, turn=1, orders=0, decision=0, pending="a"*64, tensors="b"*64)
    switch = dict(gate="family", pending=prefix["pending"])
    primary = "family" if permitted else "authority_unavailable"
    flags = ["family","declined","unknown_consequence"]
    if not permitted:
        flags.append("authority_unavailable")
    root = dict(step=5, turn=1, action=purchase, root=5, parent=None, primary=primary,
                kind="buy", offset=0, decision=0, executed=False, known=False, inputs={})
    request = dict(step=5, primary=primary, kind="buy", flags=flags, first=True, turn_first=True,
                   reconstructed=False, legacy_covered=False, consequential=False, aligned_prefix=True,
                   tensor_sha256=prefix["tensors"], choices=[], decisions=[], links={}, ancestors=[],
                   root=root, prior_auto=None, prior=None, local=None)
    probe = dict(real=dict(rank=3, error=None if permitted else "refused", movement=None),
                 view=dict(rank=3, error=None, movement=None))
    trigger = dict(status="request", seat=0, turn=1, plan=0, order_offset=0, parent=None,
                   source="proposal", origin="reconstructed", full_rank=None, refused=None, error=None,
                   decision=0, prefix_len=2, index=None, action=purchase, resources=changes(
                       state=(state(10), state(10)), request=(None, request), clone_apply=(None, probe)))
    skip = dict(status="skipped", action=None, index=None, error=None, decision=0, state=state(10))
    refusal = dict(skip, status="refused", index=2, action=purchase, error="refused")
    order = dict(source="learner", turn=1, seat=0, decision=0, index=0, log_index=10,
                 action=end, state=state(11))
    boundary = dict(source="ai_log", turn=2, seat=0, terminal=False, state=state(14))
    summary = dict(turn=3, verdict=2, winner=None, score=[5,5], power=[1.,1.], cities=[1,1])
    provenance = '{"capital_changes":[],"original_capital_id":[6,5,null]}'
    branch = dict(status="counterfactual", action=purchase, seat=0, turn=1, parent=5,
                  captures=changes(military_provenance=(provenance,provenance)),
                  decision=0, order_offset=0, resources=changes(
                      aligned_prefix=(prefix, deepcopy(prefix)), switch=(state(10), switch),
                      intervention_result=(skip, refusal),
                      next_order=(order, dict(order, source="auto_single", decision=1, index=None)),
                      next_turn=(boundary, dict(boundary, source="ai_fallback")),
                      state=(state(22), state(22)), summary=(summary, summary)))
    terminal = dict(status="terminal", resources=changes(
        aligned=(None, 22), first=(5, None), state=(state(22), state(22))))
    counts = {"requested": 2, "four_checks": 2, "skipped_exact": 1, "exact_applied": 1,
              "attribution_diagnostics": 2, "applied_kind.end_turn": 1,
              "effect": 1, "turns": 1, "first_game."+primary: 1, "first_turn."+primary: 1,
              "primary."+primary: 1, "primary.exact": 1, "flag.exact": 1,
              "kind.buy."+primary: 1, "kind.end_turn.exact": 1, "successful_orders": 22,
              "aligned_orders": 22, **{"flag."+f:1 for f in flags}}
    row = dict(key=dict(seat=0, max_turns=2), ttm=summary, native_detail=dict(counters=dict(successful_orders=22)),
               ttm_detail=dict(counters=counts, branching=[[2, 1]], replans=0, military_provenance=provenance),
               coverage=dict(requested={"buy": 1, "end_turn": 1}, covered={"end_turn": 1},
                             produce={}, turns=1, decisions=1, capture_fallbacks=0,
                             move_to_progress=0, refusals=[]))
    return row, [trigger, branch, terminal], c.fields(branch)


def test_skipped_and_refused_interventions_can_share_the_same_first_success_and_turn():
    row, events, data = branch_fixture()
    result = c.inspect_m(row, events)
    assert result["next_order_changed"] is False and result["next_turn_changed"] is False
    data["next_turn"][1]["state"] = dict(data["next_turn"][1]["state"], game="fnv1a64:"+"f"*16)
    assert c.inspect_m(row, events)["next_turn_board_changed"]


def test_successful_intervention_is_the_next_order_and_cannot_be_replaced_by_a_later_one():
    row, events, data = branch_fixture(permitted=True)
    order = data["next_order"][1]
    order.update(source="learner", index=2, decision=0, action=events[1]["action"])
    data["intervention_result"][1].update(status="applied", state=order["state"], error=None)
    assert c.inspect_m(row, events)["next_order_changed"]
    order["action"] = dict(type="end_turn")
    with pytest.raises(ValueError):
        c.inspect_m(row, events)


def test_terminal_before_next_turn_can_lack_a_successful_order():
    row, events, data = branch_fixture()
    branch = {r["field"]: r for r in events[1]["resources"]}
    branch["next_turn"]["after"] = None
    branch["summary"]["after"] = dict(row["ttm"], turn=1, verdict=1, winner=1)
    branch["state"]["after"] = data["next_order"][1]["state"]
    result = c.inspect_m(row, events)
    assert result["next_turn_changed"] is result["next_turn_board_changed"] is None
    assert result["next_order_changed"] is False and result["terminal_changed"]
    branch["next_order"]["after"] = None
    branch["state"]["after"] = data["switch"][0]
    result = c.inspect_m(row, events)
    assert result["next_order_changed"] is result["next_order_board_changed"] is None


@pytest.mark.parametrize("source", ["ai_log", "ai_fallback"])
def test_opponent_cannot_supply_first_success_from_a_pending_learner_switch(source):
    row, events, data = branch_fixture()
    order = data["next_order"][1]
    order.update(source=source, seat=1)
    if source == "ai_log":
        order["state"] = None
        # Unavailable observations remain uncomparable in isolation.
        assert c.compare_branch(data, True)["next_order_changed"] is None
    with pytest.raises(ValueError, match="first successful order"):
        c.inspect_m(row, events)


def test_terminal_wrap_must_match_final_log_even_when_draw_finalization_changes_the_board():
    row, events, data = branch_fixture()
    row["key"]["max_turns"] = 1
    row["ttm"]["turn"] = 2
    for turn, final in zip(data["next_turn"], data["state"]):
        turn.update(terminal=True, state=dict(final, game="fnv1a64:"+"a"*16))
    assert c.inspect_m(row, events)["next_turn_changed"] is False
    turn["terminal"] = False
    with pytest.raises(ValueError, match="first turn boundary"):
        c.inspect_m(row, events)
    turn["terminal"] = True
    turn["state"]["log"] = "fnv1a64:"+"3"*16
    with pytest.raises(ValueError, match="turn post-state"):
        c.inspect_m(row, events)


def test_mismatched_turn_seats_are_not_aligned():
    row, events, data = branch_fixture()
    data["next_turn"][1]["seat"] = 1
    result = c.inspect_m(row, events)
    assert result["next_turn_changed"] is result["next_turn_board_changed"] is None


def test_automatic_end_can_be_both_the_first_success_and_terminal_turn_boundary():
    row, events, data = branch_fixture()
    branch = {r["field"]: r for r in events[1]["resources"]}
    post = data["next_order"][1]["state"]
    branch["state"]["after"] = post
    branch["summary"]["after"] = dict(row["ttm"], turn=2, verdict=1, winner=1)
    data["next_turn"][1].update(source="auto_single", terminal=True, state=post)
    result = c.inspect_m(row, events)
    assert result["next_order_changed"] is False
    assert result["next_turn_changed"] and result["next_turn_board_changed"]
    data["next_turn"][1]["state"] = dict(post, game="fnv1a64:"+"f"*16)
    with pytest.raises(ValueError):
        c.inspect_m(row, events)


def test_opaque_ai_wrap_does_not_hide_the_independent_order_comparison():
    row, events, data = branch_fixture()
    data["next_turn"][0]["state"] = None
    result = c.inspect_m(row, events)
    assert result["next_order_changed"] is False
    assert result["next_turn_changed"] is result["next_turn_board_changed"] is None


@pytest.mark.parametrize("field,damage", [
    ("intervention_result", dict(decision=1)), ("intervention_result", dict(error=None)),
    ("next_order", dict(log_index=11)), ("next_order", dict(action=None)),
    ("next_order", dict(decision=0)), ("next_order", dict(state=None)),
    ("next_order", dict(error="refused")), ("next_turn", dict(turn=3)),
    ("next_turn", dict(state=None)), ("next_turn", dict(terminal=True)),
])
def test_detached_branch_evidence_fails(field, damage):
    row, events, data = branch_fixture()
    data[field][1].update(damage)
    with pytest.raises(ValueError):
        c.inspect_m(row, events)


def test_archived_attempts_require_a_pinned_receipt_and_cannot_prove_alignment(monkeypatch):
    row, events, data = branch_fixture()
    branch = {r["field"]: r for r in events[1]["resources"]}
    events[1]["resources"].remove(branch["intervention_result"])
    skip, refusal = data["intervention_result"]
    skip.pop("status")
    skip.pop("error")
    skip["terminal"] = False
    refusal.pop("status")
    branch["next_order"].update(before=skip, after=refusal)
    for turn in data["next_turn"]:
        turn.pop("source")
        turn.pop("seat")
    with pytest.raises(ValueError):
        c.inspect_m(row, events)
    with pytest.raises(ValueError, match="archive"):
        c.inspect_m(row, events, legacy=True)
    del row["ttm_detail"]["counters"]["attribution_diagnostics"]
    with pytest.raises(ValueError, match="archive"):
        c.inspect_m(row, events, legacy=True)
    monkeypatch.setattr(c, "ARCHIVED_M_FIXTURE", c.digest([row, events]))
    result = c.inspect_m(row, events, legacy=True)
    assert result["next_order_changed"] is result["next_turn_changed"] is None
    assert result["terminal_changed"] is False


@pytest.mark.parametrize("damage", ["gate", "empty", "cap", "military", "capture", "unfounded",
                                    "detached", "seat", "order_type", "early", "truncated"])
def test_counterfactual_gate_and_terminal_provenance_are_bound(damage):
    row, events, data = branch_fixture()
    branch = {r["field"]: r for r in events[1]["resources"]}
    capture, = events[1]["captures"]
    summary = branch["summary"]["after"] = dict(row["ttm"])
    if damage == "gate":
        data["switch"][1]["gate"] = "site"
    if damage == "empty":
        summary.clear()
    if damage == "cap":
        summary.update(turn=2)
    if damage == "military":
        summary.update(verdict=0, winner=0)
    if damage == "capture":
        capture["after"] = '{"original_capital_id":[5,6,null],"capital_changes":[{"military":true}]}'
    if damage == "unfounded":
        summary.update(verdict=3, winner=1)
    if damage == "detached":
        capture["before"] = '{"original_capital_id":[5,6,null],"capital_changes":[]}'
    if damage == "seat":
        data["next_turn"][1]["seat"] = 400
    if damage == "order_type":
        data["next_order"][1].update(source="cap_end", action=dict(type="move"))
    if damage == "early":
        data["next_order"][1]["turn"] = True
    if damage == "truncated":
        branch["next_turn"]["after"] = None
    with pytest.raises(ValueError):
        c.inspect_m(row, events)


def test_counterfactual_supports_a_proven_military_victory_and_rejects_broken_ownership():
    row, events, data = branch_fixture()
    branch = {r["field"]: r for r in events[1]["resources"]}
    branch["summary"]["after"] = dict(row["ttm"], turn=2, verdict=0, winner=0)
    capture, = events[1]["captures"]
    move = {"city":5, "from":1, "to":0, "military":True}
    fact = dict(original_capital_id=[6,5,None], capital_changes=[move])
    capture["after"] = json.dumps(fact)
    assert c.inspect_m(row, events)["terminal_changed"]
    for bad in [dict(city=6), dict(to=1), {"from":2}, dict(military=1), dict(military=False)]:
        capture["after"] = json.dumps(dict(fact,capital_changes=[dict(move,**bad)]))
        with pytest.raises(ValueError):
            c.inspect_m(row, events)


def test_gate_totals_distinguish_missing_aligned_and_divergent_orders():
    row, events, data = branch_fixture()
    tally = Counter()
    c.record_branch(tally, c.inspect_m(row, events))
    data["next_order"][1]["state"] = dict(data["next_order"][1]["state"], game="fnv1a64:"+"f"*16)
    c.record_branch(tally, c.inspect_m(row, events))
    branch = {r["field"]: r for r in events[1]["resources"]}
    branch["next_order"]["after"] = branch["next_turn"]["after"] = None
    branch["summary"]["after"] = dict(row["ttm"], turn=1, verdict=1, winner=1)
    branch["state"]["after"] = data["switch"][0]
    c.record_branch(tally, c.inspect_m(row, events))
    assert tally["branches.family"] == 3
    for suffix in ("changed", "unchanged", "unavailable"):
        assert tally["next_order_"+suffix+".family"] == 1
    assert tally["next_turn_unchanged.family"] == tally["terminal_unchanged.family"] == 2
    assert tally["next_turn_unavailable.family"] == tally["terminal_changed.family"] == 1


@pytest.mark.parametrize("gate,kind,extra,rank", [
    ("overflow","move",["overflow"],513), ("family","buy",["family"],None),
    ("move_to_endpoint","move_to",["family","view_unlisted"],None),
    ("site","produce",["view_unlisted"],None), ("repeat_city","produce",["repeat_city"],None),
    ("same_front","produce",["same_front"],None),
])
def test_switch_must_match_the_absent_request_and_priority(gate,kind,extra,rank):
    trigger = dict(prefix_len=512 if rank else 12, full_rank=rank)
    assert c.switch_gate(trigger,dict(flags=extra, kind=kind)) == gate
    for other in ("mandatory", "c10", "cap", "advanced"):
        with pytest.raises(ValueError):
            c.switch_gate(trigger,dict(flags=[*extra, other], kind=kind))
    with pytest.raises(ValueError):
        c.switch_gate(dict(trigger,full_rank=0),dict(flags=extra, kind=kind))


def test_cannot_inject_aggregate_decisions_or_hide_changed_checkpoints():
    row, events, _ = branch_fixture()
    row["ttm_detail"]["counters"]["next_order_changed.family"] = 1
    with pytest.raises(ValueError, match="reports"):
        c.inspect_m(row, events)
    row, events = synthetic_case()
    unknown = events[-2]
    unknown["resources"][0]["after"] = dict(unknown["before"], fog_memory="f"*64)
    with pytest.raises(ValueError, match="unperturbed"):
        c.inspect_m(row, events)


@pytest.mark.parametrize("flags,detected", [
    ({"partial"}, False),  # unrelated pre-existing escort difference
    ({"expansion", "partial"}, False),
    ({"declined", "family"}, False),  # executable, filtered out
    ({"view_unavailable"}, False),
    ({"authority_unavailable", "declined"}, True),
    ({"wrong_owner"}, True),
    ({"missing_target", "declined"}, True),
    ({"id_collision", "partial"}, True),
    ({"partner_collision", "wrong_target"}, True),
    ({"missing", "advanced"}, False),
])
def test_invalidation_needs_broken_order_or_identity(flags, detected):
    assert c.invalidated_consumer(flags, True, True) is detected
    assert not c.invalidated_consumer(flags, False, True)
    assert not c.invalidated_consumer(flags, True, False)


def repeated_tail():
    """A retained fortification and EndTurn after the same automatic end."""
    row, events = synthetic_case()
    counts = Counter(row["ttm_detail"]["counters"])
    last = events[2]
    first = deepcopy(last)
    first["action"] = dict(type="fortify", unit=7)
    a = c.fields(first)["request"][1]
    a.update(kind="fortify")
    a["root"].update(action=first["action"], kind="fortify")
    last["order_offset"] = 3
    b = c.fields(last)["request"][1]
    b["step"] = 4
    b["root"].update(offset=3, step=4, root=4)
    events.insert(2, first)
    counts.update(["kind.fortify.advanced", "primary.advanced", *("flag."+f for f in a["flags"])])
    return row, events, counts


@pytest.mark.parametrize("change", ["future", "post", "decision", "producer", "reopen", "reset"])
def test_all_retained_tail_entries_share_a_single_cutoff(change):
    row, events, counts = repeated_tail()
    c.check_samples(row, events, counts)
    first, last = events[2:4]
    r = c.fields(last)["request"][1]
    if change in ("future", "post"):
        updated = dict(c.fields(last)["state"][0], log_len=99)
        last["resources"][1]["after"] = updated
        if change == "future":
            last["resources"][1]["before"] = updated
    elif change == "decision":
        last["decision"] = r["root"]["decision"] = 1
    elif change == "producer":
        # The producer is sampled correctly. The observer may not infer
        # any such edge after advancing to the opponent.
        source = c.fields(events[1])["request"][1]["root"]
        r.update(root=source, links={"city":source}, ancestors=[source])
        last["parent"] = source["step"]
    elif change == "reopen":
        f = c.fields(first)["request"][1]
        f["reconstructed"] = f["root"]["known"] = False
        f["flags"].append("unknown_prefix")
        counts["flag.unknown_prefix"] += 1
    elif change == "reset":
        first, last = events[1:3]
        events[1:3] = last, first
    with pytest.raises(ValueError):
        c.check_samples(row, events, counts)


def test_lost_projection_stays_unknown_through_advanced_tail():
    row, events, counts = repeated_tail()
    for e in events[2:4]:
        r = c.fields(e)["request"][1]
        r["reconstructed"] = r["root"]["known"] = False
        r["flags"].append("unknown_prefix")
        counts["flag.unknown_prefix"] += 1
    c.check_samples(row, events, counts)


@pytest.mark.parametrize("stale", ["birth", "birth_source", "partner_inputs", "queue", "target", "effect", "faith"])
def test_failed_reconstruction_cannot_supply_a_later_actor_or_production_queue(stale):
    row, events, counts = repeated_tail()
    failed, later = events[2:4]
    for event in (failed, later):
        r = c.fields(event)["request"][1]
        r["reconstructed"] = r["root"]["known"] = False
        r["flags"].append("unknown_prefix")
        counts["flag.unknown_prefix"] += 1
    # The first failed action still has a known pre-state. The next one
    # cannot reuse its stale lineage, even if it mentions the same unit.
    failed["units"] = [dict(field="birth", before=dict(step=1), after=None)]
    r = c.fields(later)["request"][1]
    later["action"] = {
        "queue": dict(type="produce", city=5, item=dict(unit="scout")),
        "target": dict(type="ranged", unit=7, target=[2, 1]),
        "partner_inputs": {"type": "link_units", "unit": 7, "with": 8},
    }.get(stale, dict(type="fortify", unit=7))
    kind = later["action"]["type"]
    r["kind"] = kind
    r["root"].update(kind=kind, action=later["action"])
    counts["kind.end_turn.advanced"] -= 1
    counts[f"kind.{kind}.advanced"] += 1
    if stale == "partner_inputs":
        partner = dict(id=8, owner=0, birth=None, source=None)
        later["units"] = [dict(field=stale, before=None, after=partner)]
    elif stale == "target":
        target = dict(pos=[2, 1], city=None, units=[], visible=False, defense=None,
                      targetable_defense=False, blocked_by_defense=False,
                      targetable_units=[], blocking_units=[], war={})
        later["captures"] = [dict(field="target", before=target, after=deepcopy(target))]
        # Even an advanced tail retains both readings of the frozen M state.
        later["resources"].append(dict(field="actual_effect", before=dict(war=[]), after=dict(war=[])))
    c.check_samples(row, events, counts)
    if stale == "partner_inputs":
        later["units"][0]["before"] = partner
    elif stale == "queue":
        later["queues"] = [dict(field="projected", before=[], after=[])]
    elif stale == "target":
        later["captures"].append(dict(field="projected_target", before={}, after={}))
    elif stale == "effect":
        later["resources"].append(dict(field="projected_effect", before={}, after={}))
    elif stale == "faith":
        later["resources"].append(dict(field="faith_probe", before=dict(reconstructed=False,
            projected_government="theocracy", projected_births=[8]), after={}))
    else:
        later["units"] = [dict(field=stale, before=dict(step=1), after=None)]
    with pytest.raises(ValueError, match="projected"):
        c.check_samples(row, events, counts)


def partner_request(kind="link_units", field="with"):
    source = {"step": 4, "kind": "buy", "action": {"type": "buy", "unit": "battering_ram"}}
    planned = dict(id=19, owner=0, birth=dict(step=4, owner=0, kind="battering_ram", pos=[3, 5]), source=source)
    observed = dict(id=19, owner=None, birth=None, source=None)
    e = dict(action={"type": kind, "unit": 12, field: 19}, seat=0,
             units=[dict(field="partner_inputs", before=planned, after=observed)])
    r = dict(step=7, kind=kind, reconstructed=True, aligned_prefix=False, links={"birth": source})
    return e, r, planned, observed


@pytest.mark.parametrize("kind,field", [
    ("link_units", "with"), ("combine_units", "with"), ("swap", "other"), ("condemn_heretic", "target_unit")
])
def test_partner_lifetime_is_separate_from_presence_and_owner(kind, field):
    e, r, planned, observed = partner_request(kind, field)
    planned["owner"] = int(kind == "condemn_heretic")
    assert c.partner_witness(e, r, {"missing_target"}) == [planned["source"]]
    observed.update(deepcopy(planned))
    r["links"] = {}
    assert len(c.partner_witness(e, r, set())) == 2
    observed["owner"] = 1 - planned["owner"]
    c.partner_witness(e, r, {"wrong_target"})
    observed["owner"] = planned["owner"]
    observed["birth"]["step"] = observed["source"]["step"] = 5
    c.partner_witness(e, r, {"partner_collision", "wrong_target"})
    with pytest.raises(ValueError):
        c.partner_witness(e, r, {"wrong_target"})


@pytest.mark.parametrize("mutation", [
    lambda e,r,p,o: e["units"].clear(),
    lambda e,r,p,o: o.update(id=18),
    lambda e,r,p,o: e["action"].update({"with": True}),
    lambda e,r,p,o: p.update(owner=False),
    lambda e,r,p,o: p.update(source=None),
    lambda e,r,p,o: p["birth"].update(step=7),
    lambda e,r,p,o: o.update(source=p["source"], birth=p["birth"]),
    lambda e,r,p,o: e["units"][0].update(before=None),
    lambda e,r,p,o: o.update(owner=0),
])
def test_reject_detached_partner_evidence(mutation):
    args = partner_request()
    mutation(*args)
    with pytest.raises(ValueError):
        c.partner_witness(*args[:2], {"missing_target"})


def test_lost_partner_projection_and_advanced_tail_do_not_imply_a_collision():
    e, r, planned, observed = partner_request()
    r.update(reconstructed=False, links={})
    e["units"][0]["before"] = None
    observed.update(deepcopy(planned))
    assert c.partner_witness(e, r, {"unknown_prefix"}) == [observed["source"]]
    with pytest.raises(ValueError):
        c.partner_witness(e, r, {"unknown_prefix", "wrong_target", "partner_collision"})
    with pytest.raises(ValueError):
        c.partner_witness(e, r, {"unknown_prefix", "advanced"})
    observed.update(birth=None, source=None, owner=None)
    assert c.partner_witness(e, r, {"unknown_prefix", "advanced"}) == []


def m_from_release():
    """Guarded T3, seat 1, 100123. Preserve the observed expansion and terminal entry."""
    path = Path(__file__).resolve().parents[1] / "fixtures/av2_m_t3.jsonl.gz"
    row, *events = map(c.decode, gzip.decompress(path.read_bytes()).splitlines())
    assert c.digest([row, events]) == "5e3cf1a3f913217ebe90e6958e1cdef61265bc7844dffb0ec7f5f6d4ebabaf6f"
    return row, events


def inspect_release(row, events):
    c.common(row, events, "fixture", dict(design=dict(arms=["N", "M"], variant="M", executor="L")))
    return c.inspect_m(row, events)


def test_native_m_log_matches_the_actual_step_and_the_unreplayed_native_tail():
    row, events = m_from_release()
    result = inspect_release(row, events)
    assert result["gate"] == "move_to_endpoint" and result["native_order_prefix"] == 7
    assert result["native_first"]["action"] == dict(type="move", unit=3, to=[5, 9])
    assert result["first"] == 4 and result["consequential"] is None
    assert result["terminal_log_changed"] and not result["terminal_board_changed"]


@pytest.mark.parametrize("damage", [
    "native_tail", "expected", "both_untyped", "other_move", "other_seat", "proposal",
    "ai", "automatic", "reconstructed", "refused", "decision", "step", "turn", "offset",
    "start", "end", "false_index", "wrong_game", "different_error", "log_prefix_bool",
])
def test_native_m_log_cannot_contradict_its_retained_expansion(damage):
    row, events = m_from_release()
    log = next(e for e in events if e["status"] == "native_first_log")
    data = {x["field"]: x for x in log["resources"]}
    tail = next(x for x in events[-1]["resources"] if x["field"] == "aligned")
    if damage == "native_tail":
        tail["before"] = None
    elif damage == "expected":
        data["entry"]["before"][1]["unit"] += 1
    elif damage == "both_untyped":
        data["entry"]["before"] = tail["before"] = [True, {"type": "end_turn"}]
    elif damage == "other_move":
        log["action"]["to"] = data["entry"]["after"][1]["to"] = [4, 9]
    elif damage == "other_seat":
        log["seat"] = data["entry"]["after"][0] = 0
    elif damage in {"proposal", "ai", "automatic"}:
        log["source"] = "ai_log" if damage == "ai" else damage
    elif damage == "reconstructed":
        log["origin"] = "reconstructed"
    elif damage == "refused":
        log["refused"] = True
    elif damage == "decision":
        log["decision"] += 1
    elif damage == "step":
        data["aligned"]["after"] += 1
    elif damage == "turn":
        log["turn"] += 1
    elif damage == "offset":
        log["order_offset"] = 512
    elif damage == "start":
        data["state"]["before"]["log_len"] -= 1
    elif damage == "end":
        data["state"]["after"]["log_len"] += 1
    elif damage == "false_index":
        log.update(prefix_len=15, index=4)
    elif damage == "wrong_game":
        log["before"]["game"] = data["state"]["before"]["game"] = "fnv1a64:0000000000000000"
    elif damage == "different_error":
        log["error"] = "not your unit"
    else:
        data["aligned"]["after"] = True
    with pytest.raises(ValueError):
        inspect_release(row, events)


def test_m_ai_offset_indexes_the_log_entry_but_effects_belong_to_the_whole_batch():
    row, events = m_from_release()
    log = events[1]
    parts = {x["field"]: x for x in log["resources"]}
    log.update(seat=0, source="ai_log", order_offset=2)
    parts["entry"]["after"][0] = 0
    parts["state"]["before"]["log_len"] -= 2
    parts["state"]["after"]["log_len"] += 1
    native = parts["entry"]["before"]
    c.check_native_m_log(row, [log], log, native)
    assert c.location(log)["state_scope"] == "ai_batch"
    for change in (dict(seat=1), dict(order_offset=0), dict(source="learner_attempt")):
        with pytest.raises(ValueError):
            c.check_native_m_log(row, [log], dict(log, **change), native)


@pytest.mark.parametrize("fallback", [False, True])
def test_m_single_step_witness_joins_an_automatic_or_selected_end(fallback):
    row, events = m_from_release()
    log, actual = events[1], events[4]
    step = c.fields(actual)["step"][1]
    before, after = c.fields(actual)["state"]
    row["ttm_detail"]["counters"]["aligned_orders"] = before["log_len"]
    log.update(decision=actual["decision"], action=actual["action"], source="automatic",
               before=actual["before"], after=actual["after"])
    if fallback:
        actual.update(source="fallback", status="synthetic_ends")
        log["source"] = "learner_attempt"
    parts = {x["field"]: x for x in log["resources"]}
    parts["aligned"].update(before=before["log_len"], after=step)
    parts["entry"].update(after=[actual["seat"], actual["action"]])
    parts["state"].update(before=before, after=after)
    native = parts["entry"]["before"]
    c.check_native_m_log(row, [actual, log], log, native)
    with pytest.raises(ValueError):
        c.check_native_m_log(row, [dict(actual, decision=0), log], log, native)


def test_lone_native_tail_needs_an_entry_even_with_no_differing_m_order():
    row, events = synthetic_case()
    row["native_detail"]["counters"]["successful_orders"] += 1
    with pytest.raises(ValueError):
        c.inspect_m(row, events)
    tail = next(x for x in events[-1]["resources"] if x["field"] == "aligned")
    tail["before"] = [0, {"type": "end_turn"}]
    assert c.inspect_m(row, events)["native_first"] is None
