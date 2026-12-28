"""Read a closed Task 29 Screen1 map offline. No constructor or map authority."""
from hashlib import sha256
from pathlib import Path

from . import causes, gates, interventions, trajectories
from .causes import require, same, uint


_FILES = {"uses.jsonl", "outcomes.jsonl", "events.jsonl", "samples.jsonl", "sha256.json"}
_OUTCOME = {"schema", "key", "variant", "executor", "run_sha256", "native", "ttm",
            "coverage", "native_detail", "ttm_detail"}
_ARM = {"id", "victory_type", "end_cause", "military_provenance", "alive", "turns", "growth", "spend",
        "branching", "overflows", "caps", "replans", "cpu_ns", "wall_ns", "counters", "snapshots"}
_COVERAGE = {"requested", "covered", "produce", "move_to_progress", "refusals", "decisions",
             "turns", "capture_fallbacks"}
_EVENT = {"schema", "key", "arm", "sequence", "turn", "seat", "decision", "plan", "frame",
          "parent", "order_offset", "source", "origin", "action", "prefix_len", "index",
          "full_rank", "refused", "error", "before", "after", "units", "queues", "resources",
          "captures", "status", "end_cause"}


def _keys(run, spec, seed):
    require(causes.digest(spec) == run and spec["schema"] == "av2.run/1"
            and spec["command"] == "interventions", "wrong Screen1 run")
    design, seeds = spec["design"], spec["seeds"]
    config, executor = design["config"], design["executor"]
    require(design["study"] == "screen1" and same(design["modes"], [True])
            and executor in ("U", "L", "R", "V") and design["arms"] == ["N", executor]
            and uint(seed) and seed in seeds and seeds == sorted(seeds), "wrong Screen1 design or seed")
    keys = [k for k in interventions.screen_keys(seeds)
            if k["seed"] == seed and k["opp"] == config["seats"][1]]
    require(keys and same(keys[0]["max_turns"], config["max_turns"]), "wrong Screen1 matchup")
    return keys


def _records(path, sums):
    """Hash the exact bytes decoded, including each required JSONL terminator."""
    digest = sha256()
    with path.open("rb") as stream:
        for i, line in enumerate(stream, 1):
            require(line.endswith(b"\n"), f"partial line {i} in {path}")
            digest.update(line)
            row = causes.decode(line.decode("utf-8"))
            require(isinstance(row, dict), f"invalid record {i} in {path}")
            yield row
    sums[path.name] = digest.hexdigest()


def _u64(n):
    return uint(n) and n < 2**64


def _counts(counts):
    return isinstance(counts, dict) and all(_u64(n) for n in counts.values())


def _check_outcome(key, row, run, design):
    require(row.keys() == _OUTCOME and row["schema"] == "av2.outcome/1"
            and same(row["key"], key) and row["run_sha256"] == run
            and row["variant"] == design["variant"] and row["executor"] == design["executor"],
            "outcome does not belong to Screen1 case")
    trajectories.validate(row)
    coverage = row["coverage"]
    require(coverage.keys() == _COVERAGE and isinstance(coverage["refusals"], list)
            and all(uint(t) and t < 2**32 and isinstance(a, dict) for t, a in coverage["refusals"])
            and all(_u64(coverage[k]) for k in ("turns", "decisions", "capture_fallbacks", "move_to_progress"))
            and all(_counts(coverage[k]) for k in ("requested", "covered", "produce"))
            and all(n <= coverage["requested"].get(k, 0) for k, n in coverage["covered"].items()),
            "invalid Screen1 coverage")
    for side, arm in zip(("native", "ttm"), design["arms"], strict=True):
        _check_arm(key, row, side, arm)


def _check_arm(key, row, side, arm):
    gates._validate_arm(row[side], key["seat"], key["max_turns"], side)
    detail = row[side + "_detail"]
    require(detail.keys() == _ARM and detail["id"] == arm and _counts(detail["counters"])
            and all(isinstance(detail[k], str) for k in ("victory_type", "military_provenance"))
            and all(_u64(detail[k]) for k in ("overflows", "caps", "replans", "cpu_ns", "wall_ns"))
            and isinstance(detail["branching"], list), f"invalid {arm} detail")
    last = -1
    for width, count in detail["branching"]:
        require(uint(width) and last < width < 2**32 and _u64(count), "invalid branching histogram")
        last = width


def _check_envelope(e):
    """Check the wire types. The treatment readers interpret actions and changes."""
    require(e.keys() == _EVENT and isinstance(e["status"], str)
            and (e["end_cause"] is None) == (e["status"] != "terminal")
            and e["source"] in ("ai_log", "proposal", "learner_attempt", "automatic", "fallback", "boundary")
            and e["origin"] in ("observed", "reconstructed")
            and all(_u64(e[k]) for k in ("seat", "decision", "prefix_len"))
            and all(uint(e[k]) and e[k] < 2**32 for k in ("turn", "order_offset"))
            and all(e[k] is None or _u64(e[k]) for k in ("plan", "frame", "parent", "full_rank"))
            and (e["action"] is None or isinstance(e["action"], dict))
            and (e["error"] is None or isinstance(e["error"], str))
            and (e["refused"] is None or type(e["refused"]) is bool),
            "invalid Screen1 event envelope")
    for stamp in (e["before"], e["after"]):
        require(stamp.keys() == {"game", "log", "visible"} and all(isinstance(v, str) for v in stamp.values()),
                "invalid event digests")
    for name in ("units", "queues", "resources", "captures"):
        require(isinstance(e[name], list) and all(c.keys() == {"field", "before", "after"}
                and isinstance(c["field"], str) for c in e[name]), f"invalid event {name}")


def _check_events(key, row, events):
    for event in events:
        _check_envelope(event)

    # Both paired producers emit all of N before the treatment. Do not sort
    # by arm or filter unknown events out of the evidence.
    split = sum(e["arm"] == "N" for e in events)
    for side, arm, group in (("native", "N", events[:split]),
                             ("ttm", row["executor"], events[split:])):
        # Menu executors report the completed turn after the terminal advance.
        # A terminal reset has no report. Native and U never emit these reports.
        menu = arm in ("L", "R", "V")
        reports = row["coverage"]["turns"] if menu else 0
        causes.check_events(key, arm, group, executor_report=bool(reports))
        require(sum(e["status"] == "teacher_turn" for e in group) == reports,
                "wrong number of teacher reports")
        end = group[-2 if reports else -1]
        cause = row[side + "_detail"]["end_cause"]
        require(end["source"] == "boundary" and end["origin"] == "observed"
                and end["seat"] == key["seat"] and end["turn"] == row[side]["turn"]
                and end["action"] is end["index"] is end["error"] is end["refused"] is None
                and end["prefix_len"] == 0 and (not menu or end["decision"] == row["coverage"]["decisions"])
                and end["end_cause"] == cause
                and (cause == "finished" or cause == "turn_cap" and end["turn"] == key["max_turns"] + 1),
                f"detached {arm} terminal")


def iter_shard(directory, run, spec, seed):
    """Yield (use CaseKey, OutcomeRow, events) in runner order for one map.

    Supply a closed, immutable seed directory and its authenticated run SHA
    and RunSpec in wire order. Exhaust the iterator before accepting any
    evidence. Trailing records and the checksums are checked at exhaustion.
    The caller verifies custody, manifests, build, full grid, constructor
    accounting and treatment-specific receipts and paths separately.
    """
    directory = Path(directory)
    try:
        keys = iter(_keys(run, spec, seed))
        require(directory.name == str(seed) and not directory.is_symlink() and directory.is_dir(),
                "expected a closed Screen1 map directory")
        files = list(directory.iterdir())
        require({p.name for p in files} == _FILES and all(not p.is_symlink() and p.is_file() for p in files),
                "unexpected or missing Screen1 shard file")
        require((directory / "samples.jsonl").stat().st_size == 0, "unexpected Screen1 samples")
        sums = {"samples.jsonl": sha256(b"").hexdigest()}
        uses = _records(directory / "uses.jsonl", sums)
        rows = _records(directory / "outcomes.jsonl", sums)
        events = _records(directory / "events.jsonl", sums)
        for row, group in causes.groups(events, rows):
            key, use = next(keys, None), next(uses, None)
            require(key is not None and same(use, key), "wrong or out-of-order Screen1 use")
            _check_outcome(key, row, run, spec["design"])
            _check_events(key, row, group)
            yield use, row, group
            del group
        require(next(keys, None) is None and next(uses, None) is None, "incomplete or extra Screen1 records")
        # runner::resume_map compares compact BTreeMap bytes, without a newline.
        require((directory / "sha256.json").read_bytes() == causes.compact(sums, sort=True),
                "changed Screen1 shard or checksum manifest")
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as error:
        raise ValueError("malformed Screen1 shard or run") from error
