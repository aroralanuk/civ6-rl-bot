"""Offline Task 29 Screen1 reduction for a closed, immutable serial sweep (HOLD)."""
from collections import deque
from collections.abc import Iterable, Sequence
from copy import deepcopy
import json
from pathlib import Path

from . import (gates, interventions, screen_evidence, screen_pairs, screen_receipts,
               screen_replans, screen_shards, screen_starts)
from .causes import compact, require, same


def _slot(key):
    require(isinstance(key, dict), "invalid Screen1 key")
    return (*interventions._panel_key(key), key["opp"])


def _controls(seeds, assignments):
    remaining = {_slot(key): key for key in interventions.screen_keys(seeds)}
    fixed = {}
    require(isinstance(assignments, Iterable), "expected independent Screen1 controls")
    for record in assignments:
        require(isinstance(record, (tuple, list)) and len(record) == 4, "invalid Screen1 control")
        key, origin, native, path = record
        slot = _slot(key)
        expected = remaining.pop(slot, None)
        require(expected is not None and screen_pairs._matches_key(key, expected),
                "duplicate or unexpected Screen1 control")
        require(all(type(d) is str and screen_starts._hex(d) for d in (origin, path)),
                "invalid Screen1 control digest")
        gates._validate_arm(native, key["seat"], key["max_turns"], "Screen1 N")
        require(all(n < 2**32 for n in native["cities"]), "Screen1 N city count exceeds snapshot range")
        fixed[slot] = expected, origin, deepcopy(native), path
    require(not remaining, "missing Screen1 control")
    return fixed


def read_controls(path, seeds, *, expected_sha256):
    """Derive verify() assignments from a separately committed native JSONL file.

    Each record contains exactly key, native, native_detail and events (N
    only), using existing Rust field names. Supply the file commitment from
    an independent source established before reading treatments. The caller
    authenticates that source, release, roster and physical start accounting.
    No assignments escape on a bad final record, wrong roster or stale file.
    """
    path = Path(path)
    require(type(expected_sha256) is str and screen_starts._hex(expected_sha256)
            and path.is_file() and not path.is_symlink(), "invalid native file or commitment")
    sums = {}

    def assignments():
        for record in screen_shards._records(path, sums):
            yield screen_receipts.native_control(record)

    try:
        fixed = _controls(seeds, assignments())
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as error:
        raise ValueError("malformed independent native control") from error
    require(sums[path.name] == expected_sha256, "native file differs from independent commitment")
    return list(fixed.values())


def _observations(rows):
    while rows:
        design, treatment, origin, row = json.loads(rows.popleft())
        # execution.summarize uses only the list length and unrestricted
        # requires an empty list. The receipt already checked each refusal.
        coverage = row["coverage"]
        coverage["refusals"] = [None] * coverage["refusals"]
        yield design, treatment, origin, row


def verify(directory, seeds, stderr, assignments, *, build_sha256, protocol_sha256,
           split_sha256, inputs_sha256, include_replans=False):
    """Return interventions.screen_panel for one fresh, one-worker interventions/ tree.

    Supply one independently fixed (CaseKey, origin_sha256, native summary,
    native_path_sha256) for each of the 72 keys, in any order. The output
    of read_controls() can be used directly. The digests follow
    screen_receipts.verify. The caller establishes control provenance,
    custody, freshness, and the ordered maps and commitments required by
    screen_evidence.verify. This grants no authority or promotion.

    Set include_replans=True to compare every positive-budget planner with
    its legacy, zero-budget and peer controls. This rereads immutable files
    only after successful verification of all 4,032 pairs.
    """
    require(isinstance(seeds, Sequence), "expected ordered Screen1 maps")
    seeds = tuple(seeds)
    fixed = _controls(seeds, assignments)
    require(type(include_replans) is bool, "invalid continuation option")
    follow = screen_replans.Index(directory) if include_replans else None
    rows = deque()

    def check_pair(run, spec, use, row, events):
        receipt = screen_receipts.verify(run, spec, use, row, events)
        _, origin, native, path = fixed[_slot(use)]
        case = f"{run} {use}"
        require(receipt["origin_sha256"] == origin, f"wrong Screen1 origin for {case}")
        require(receipt["native_path_sha256"] == path, f"wrong Screen1 native path for {case}")
        require(same(row["native"], native), f"wrong Screen1 native summary for {case}")
        if follow is not None:
            follow.record(run, spec, use)
        settings = spec["design"]["settings"]
        # Detach the verified outcome before the reader resumes. Keep no
        # events, offers, reports or refused actions across callbacks.
        coverage = dict(row["coverage"], refusals=receipt["refusals"])
        rows.append(compact([settings["contrast_sha256"], settings["treatment"],
                             receipt["origin_sha256"], dict(row, coverage=coverage)]))

    counts = screen_evidence.verify(
        directory, seeds, stderr, build_sha256=build_sha256, protocol_sha256=protocol_sha256,
        split_sha256=split_sha256, inputs_sha256=inputs_sha256, check_pair=check_pair)
    require(same(counts, dict(runs=112, shards=1344, pairs=4032, starts=8064))
            and len(rows) == counts["pairs"], "incomplete serial Screen1 sweep")
    result = interventions.screen_panel(seeds, (v[:3] for v in fixed.values()), _observations(rows))
    if follow is not None:
        result["continuations"] = follow.summarize(seeds, result["panels"])
    return result
