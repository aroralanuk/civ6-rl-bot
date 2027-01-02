"""Invented Screen1 shards only. No campaign, roster or constructors."""
from hashlib import sha256
from itertools import product
import json

import pytest

from scripts.av2 import causes, screen_shards


SEEDS = list(range(760100, 760112))
SEED = SEEDS[3]
STREAMS = ("events.jsonl", "outcomes.jsonl", "samples.jsonl", "uses.jsonl")


def _seal(directory):
    sums = {name: sha256((directory / name).read_bytes()).hexdigest() for name in STREAMS}
    (directory / "sha256.json").write_bytes(causes.compact(sums))


def _case(key, run, design, reset):
    mode = design["executor"]
    menu = mode != "U"
    # Exercise both terminal clocks, including the post-cap advance.
    played = 2 if menu else key["max_turns"]
    turn, cause = (played, "finished") if menu else (played + 1, "turn_cap")
    summary = dict(winner=key["seat"] if menu else None, turn=turn, verdict=0 if menu else 2,
                   score=[5, 4], cities=[2, 0], power=[4., 1.])
    state = dict(alive=[True, False], growth=[2, 0], spend=[0, 0])
    snapshots = [dict(horizon=h, at_risk=h <= played, terminal=h >= played, score=summary["score"],
                      cities=summary["cities"], power=summary["power"], **state)
                 for h in (25, 50, 100, 150, 250)]
    detail = dict(id="N", victory_type="domination" if menu else "draw", end_cause=cause, military_provenance="{}",
                  turns=played, branching=[], overflows=0, caps=0, replans=0, cpu_ns=0, wall_ns=42,
                  counters={}, snapshots=snapshots, **state)
    turns = int(not reset)
    coverage = dict(requested={}, covered={}, produce={}, move_to_progress=0, refusals=[],
                    decisions=turns, turns=turns, capture_fallbacks=0)
    row = dict(schema="av2.outcome/1", run_sha256=run, key=key.copy(), variant=design["variant"],
               executor=mode, native=summary, ttm=summary.copy(), coverage=coverage,
               native_detail=detail, ttm_detail=dict(detail, id=mode))
    stamp = dict(game="fnv1a64:" + "0"*16, log="fnv1a64:" + "1"*16, visible="2"*64)

    def event(arm, sequence, status, **changes):
        record = dict(schema="av2.event/1", key=key.copy(), arm=arm, sequence=sequence,
                      turn=1, seat=key["seat"], decision=0, plan=None, frame=None, parent=None,
                      order_offset=0, source="boundary", origin="observed", action=None, prefix_len=0,
                      index=None, full_rank=None, refused=None, error=None, before=stamp, after=stamp,
                      units=[], queues=[], resources=[], captures=[], status=status, end_cause=None)
        return dict(record, **changes)

    events = [event("N", 0, "ai_batch", seat=0, source="ai_log"),
              event("N", 1, "terminal", turn=turn, end_cause=cause)]
    if reset:
        events.append(event(mode, 0, "ai_batch", seat=0, source="ai_log"))
    elif menu:
        events.append(event(mode, 0, "applied", source="learner_attempt", index=0, prefix_len=1,
                            action={"type": "end_turn"}, refused=False))
    else:
        events.append(event(mode, 0, "replay_batch", source="proposal"))
    events.append(event(mode, 1, "terminal", decision=turns if menu else 0, turn=turn, end_cause=cause))
    if menu and turns:
        # Audit::report describes the turn just played, after the terminal advance.
        events.append(event(mode, 2, "teacher_turn", decision=1, plan=1))
    return key, row, events


def _shard(tmp_path, opp="Random", mode="V", reset=False):
    limit = 100 if opp == "Random" else 250
    teacher = "Advanced" if mode == "U" else "Learner"
    variant = {"U": "U-site", "L": "M", "R": "F-R-0-fresh", "V": "M-V-2-checkpoint"}[mode]
    config = dict(seats=[teacher, opp, "Basic"], max_turns=limit)
    design = dict(study="screen1", config=config, modes=[True], arms=["N", mode],
                  variant=variant, executor=mode, profile=variant[0])
    # Only the fields used by the shard reader. Manifest authentication belongs to the caller.
    spec = dict(schema="av2.run/1", command="interventions", workers=1, design=design, seeds=SEEDS.copy())
    run = causes.digest(spec)
    directory = tmp_path / run / str(SEED)
    directory.mkdir(parents=True)
    cases = []
    for seat, rep in product(range(2), range(2 if opp == "Random" else 1)):
        word = (0xB1 << 56) | (SEED << 8) | (seat << 4) | rep
        key = dict(study="screen1", seed=SEED, seat=seat, fog_honest=True, replicate=rep,
                   opponent_seed_salt=word ^ SEED ^ (1-seat) if opp == "Random" else 0,
                   opp=opp, free_cities="Basic", max_turns=limit)
        cases.append(_case(key, run, design, reset))
    streams = {"uses.jsonl": [k for k, _, _ in cases], "outcomes.jsonl": [r for _, r, _ in cases],
               "events.jsonl": [e for _, _, events in cases for e in events], "samples.jsonl": []}
    for name, records in streams.items():
        (directory / name).write_bytes(b"".join(causes.compact(r) + b"\n" for r in records))
    _seal(directory)
    return (directory, run, spec, SEED), cases


@pytest.mark.parametrize("opp", ["Basic", "Random"])
@pytest.mark.parametrize("mode,reset", [("U", False), ("L", False), ("R", False), ("V", False), ("V", True)])
def test_yields_each_pair_in_runner_order(tmp_path, opp, mode, reset):
    args, cases = _shard(tmp_path, opp, mode, reset)
    assert list(screen_shards.iter_shard(*args)) == cases


@pytest.fixture
def shard(tmp_path):
    return _shard(tmp_path)[0]


def _reject(args):
    with pytest.raises(ValueError):
        list(screen_shards.iter_shard(*args))


@pytest.mark.parametrize("fault", ["run", "spec", "seed", "alias", "partial", "wrong_name"])
def test_shard_is_bound_to_the_requested_run_and_map(shard, fault):
    directory, run, spec, seed = shard
    if fault == "run":
        run = "0"*64
    elif fault == "spec":
        spec["workers"] = 2
    elif fault == "seed":
        seed = SEEDS[4]
    elif fault == "alias":
        seed = float(seed)
    else:
        directory = directory.rename(directory.with_name(f"{seed}.partial" if fault == "partial" else "1"))
    _reject((directory, run, spec, seed))


@pytest.mark.parametrize("fault", ["seed", "study", "mode", "arms", "opponent", "horizon"])
def test_rehashed_run_still_requires_the_declared_screen1_matchup(shard, fault):
    directory, old, spec, seed = shard
    design = spec["design"]
    if fault == "seed":
        spec["seeds"].remove(seed)
        spec["seeds"].append(SEEDS[-1] + 1)
    elif fault == "study":
        design["study"] = "screen2"
    elif fault == "mode":
        design["modes"] = [1]
    elif fault == "arms":
        design["arms"].reverse()
    elif fault == "opponent":
        design["config"]["seats"][1] = "Basic"
    else:
        design["config"]["max_turns"] = 250
    run = causes.digest(spec)
    directory = directory.parent.rename(directory.parent.with_name(run)) / str(seed)
    path = directory / "outcomes.jsonl"
    path.write_bytes(path.read_bytes().replace(old.encode(), run.encode()))
    _seal(directory)
    _reject((directory, run, spec, seed))


@pytest.mark.parametrize("fault", ["extra", "missing", "directory", "symlink", "linked_map", "samples"])
def test_only_the_closed_runner_files_are_accepted(shard, fault):
    directory = shard[0]
    path = directory / "samples.jsonl"
    if fault == "extra":
        (directory / "notes.json").write_bytes(b"{}")
    elif fault == "linked_map":
        original = directory.rename(directory.with_suffix(".partial"))
        directory.symlink_to(original, target_is_directory=True)
    elif fault == "samples":
        path.write_bytes(b"{}\n")
        _seal(directory)
    else:
        path.unlink()
        if fault == "directory":
            path.mkdir()
        elif fault == "symlink":
            target = directory.parent / "empty"
            target.touch()
            path.symlink_to(target)
    _reject(shard)


@pytest.mark.parametrize("name", [*STREAMS, "sha256.json"])
def test_checksums_bind_the_exact_bytes(shard, name):
    path = shard[0] / name
    path.write_bytes(b" " + path.read_bytes())
    _reject(shard)


@pytest.mark.parametrize("name", ["uses.jsonl", "outcomes.jsonl", "events.jsonl"])
@pytest.mark.parametrize("fault", ["short", "extra", "swap", "truncated", "duplicate", "alias", "null", "bom"])
def test_rehashed_bad_records_or_order_fail(shard, name, fault):
    path = shard[0] / name
    lines = path.read_bytes().splitlines(keepends=True)
    if fault == "short":
        lines.pop()
    elif fault == "extra":
        lines.append(lines[0])
    elif fault == "swap":
        lines[0], lines[1] = lines[1], lines[0]
    elif fault == "truncated":
        lines[-1] = lines[-1].rstrip()
    elif fault == "duplicate":
        lines[0] = lines[0].replace(b'"seat":0', b'"seat":0,"seat":0', 1)
    elif fault == "alias":
        lines[0] = lines[0].replace(b'"seat":0', b'"seat":false', 1)
    elif fault == "null":
        lines[0] = b"null\n"
    else:
        lines[0] = b"\xef\xbb\xbf" + lines[0]
    path.write_bytes(b"".join(lines))
    _seal(shard[0])
    _reject(shard)


def test_even_matching_streams_cannot_change_a_random_salt(shard):
    old = str(json.loads((shard[0] / "uses.jsonl").read_bytes().splitlines()[0])["opponent_seed_salt"])
    for name in STREAMS:
        path = shard[0] / name
        path.write_bytes(path.read_bytes().replace(old.encode(), b"0"))
    _seal(shard[0])
    _reject(shard)


def test_omitting_a_whole_case_from_every_stream_is_not_a_complete_shard(shard):
    for name, count in (("uses.jsonl", 1), ("outcomes.jsonl", 1), ("events.jsonl", 5)):
        path = shard[0] / name
        path.write_bytes(b"".join(path.read_bytes().splitlines(keepends=True)[:-count]))
    _seal(shard[0])
    _reject(shard)


def test_each_arm_must_be_contiguous_even_if_its_sequence_is_intact(shard):
    path = shard[0] / "events.jsonl"
    lines = path.read_bytes().splitlines(keepends=True)
    lines[1], lines[2] = lines[2], lines[1]
    path.write_bytes(b"".join(lines))
    _seal(shard[0])
    _reject(shard)


@pytest.mark.parametrize("change", [
    {"schema": "av2.outcome/2"}, {"run_sha256": "a"*64}, {"executor": "U"}, {"variant": "M"},
    {"native_detail.id": "V"}, {"ttm_detail.id": "N"}, {"native.turn": 1}, {"ttm.turn": 1},
    {"ttm_detail.end_cause": "turn_cap"}, {"coverage.turns": True}, {"native": None}, {"extra": 1},
    {"coverage.decisions": 3}, {"coverage.covered": {"buy": 1}}, {"ttm_detail.counters": {"k": False}},
    {"coverage.extra": 0}, {"native_detail.extra": 0}, {"native_detail.branching": [[2, 1], [1, 2]]},
])
def test_outcome_and_both_terminals_must_join(shard, change):
    path = shard[0] / "outcomes.jsonl"
    lines = path.read_bytes().splitlines(keepends=True)
    row = json.loads(lines[0])
    for field, value in change.items():
        if "." in field:
            parent, field = field.split(".")
            row[parent][field] = value
        else:
            row[field] = value
    lines[0] = causes.compact(row) + b"\n"
    path.write_bytes(b"".join(lines))
    _seal(shard[0])
    _reject(shard)


@pytest.mark.parametrize("i,change", [
    (0, {"schema": "av2.event/2"}), (0, {"arm": "U"}), (0, {"sequence": False}),
    (0, {"source": "other"}), (0, {"origin": None}), (0, {"before": {}}), (0, {"units": [None]}),
    (2, {"decision": 2**64}), (2, {"order_offset": 2**32}), (2, {"frame": True}), (2, {"refused": 0}),
    (0, {"end_cause": "finished"}), (0, {"status": "terminal"}), (1, {"status": "ai_batch"}),
    (1, {"seat": False}), (1, {"error": "failed"}), (2, {"index": 1}), (2, {"sequence": 2}),
    (2, {"arm": "N"}), (3, {"end_cause": None}), (3, {"status": "applied"}),
    (1, {"action": {"type": "end_turn"}}), (3, {"prefix_len": 1, "index": 0}),
    (4, {"status": "terminal"}), (4, {"decision": 2}), (4, {"comparison_variant": "M"}),
])
def test_event_arms_sequences_boundaries_and_reports(shard, i, change):
    path = shard[0] / "events.jsonl"
    lines = path.read_bytes().splitlines(keepends=True)
    lines[i] = causes.compact(dict(json.loads(lines[i]), **change)) + b"\n"
    path.write_bytes(b"".join(lines))
    _seal(shard[0])
    _reject(shard)


def test_matching_turn_cap_must_be_at_the_limit(shard):
    for name in ("outcomes.jsonl", "events.jsonl"):
        path = shard[0] / name
        path.write_bytes(path.read_bytes().replace(b'"finished"', b'"turn_cap"'))
    _seal(shard[0])
    _reject(shard)


@pytest.mark.parametrize("value", [b"NaN", b"Infinity", b"1e999", b'"\xff"'])
def test_late_invalid_json_fails_during_streaming(shard, value):
    path = shard[0] / "events.jsonl"
    lines = path.read_bytes().splitlines(keepends=True)
    change = b'{"field":"x","before":null,"after":' + value + b'}'
    lines[-1] = lines[-1].replace(b'"resources":[]', b'"resources":[' + change + b']')
    path.write_bytes(b"".join(lines))
    _seal(shard[0])
    reader = screen_shards.iter_shard(*shard)
    assert next(reader)[0]["replicate"] == 0
    with pytest.raises(ValueError):
        list(reader)
