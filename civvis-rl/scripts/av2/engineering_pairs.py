"""Offline Task 29 join for the short engineering menu and replay fixtures."""
from collections import Counter
from itertools import product

from . import (boundary, execution, interventions, menu_trials, replay_receipts,
               screen_cadence, screen_receipts as receipts, screen_shards, turn_receipts)
from .causes import fields, require, same


_MENU_SCHEDULE = tuple((name, "Basic", 0) for name in menu_trials.LABELS)
_REPLAY_SCHEDULE = (("U", "Basic", 0), ("U-no-endpoints", "Basic", 0), ("U-without-Q", "Basic", 0),
                    ("U", "Random", 0), ("U", "Random", 1))
_NATIVE_EVENTS = 7  # Two live seats for three turns, then the finalizer.


def _control_keys():
    # engineering_native_controls emits both Basic seats before the Random replicates.
    for seat in range(2):
        yield menu_trials.engineering_key(seat)
    for seat, rep in product(range(2), repeat=2):
        key = menu_trials.engineering_key(seat)
        seed = key["seed"]
        word = (0xb1 << 56) | (seed << 8) | (seat << 4) | rep
        yield dict(key, opp="Random", replicate=rep, opponent_seed_salt=word ^ seed ^ (1 - seat))


def _random_streams(streams):
    # Mirror av2_replay_pairs. Only the opponent can use the replicate salt.
    require(len({events[-1]["after"]["log"] for events in streams}) == 4, "reused Random log")
    for seat, (first, second) in enumerate(zip(streams[::2], streams[1::2], strict=True)):
        require(same(first[0]["before"], second[0]["before"]), "different Random reset")
        for a, b in zip(first, second, strict=True):
            if a["after"] != b["after"] or screen_cadence.clock(a) != screen_cadence.clock(b):
                require(a["seat"] == 1 - seat and a["after"]["log"] != b["after"]["log"],
                        "Random streams diverged outside an opponent order")
                break


def _controls(records, clocked):
    fixed, paths, histories = {}, set(), set()
    random = []
    for expected, record in zip(_control_keys(), records, strict=True):
        require(isinstance(record, dict) and same(record["key"], expected), "wrong engineering native key or order")
        key, origin, native, path = receipts.native_control(record)
        events = record["events"]
        # Cadence checks every event in a clocked arm. Each paired N commits
        # to this entire path and check_opening binds the other arm's mode.
        require((screen_cadence.clock(events[0]) is not None) == clocked, "wrong engineering seat clock mode")
        require(len(events) == _NATIVE_EVENTS and events[-1]["end_cause"] == "turn_cap",
                "expected a three-turn native control")
        fixed[key["seat"], key["opp"], key["replicate"]] = key, origin, native, path
        paths.add(path)
        # The commitment includes CaseKey on every event. Also compare the
        # observed gameplay and log so relabeling one stream cannot create two.
        histories.add(tuple((e["after"]["game"], e["after"]["log"]) for e in events))
        if key["opp"] == "Random":
            random.append(events)
    require(len(histories) == len(paths) == 6, "expected six distinct native paths")
    _random_streams(random)
    return fixed, sorted(paths)


def _menu(case, played, settings):
    # These short trials use the F/M labels directly. verified_transcript
    # reserves its engineering labels for the separate Task 28 dispatcher.
    row = case["row"]
    turn_receipts.validate_path(row, case["events"], settings)
    choices, reports = interventions.transcript(case)
    require(choices, "missing engineering menu decisions")
    execution.validate_reports(row, settings, reports)
    turn_receipts.validate(row, choices, reports, settings)
    execution.summarize([row], settings)
    receipts._menu_spend(played, row["key"]["seat"], row["ttm_detail"])

    caps = 0
    for event in played:
        if event["status"] in ("terminal", "teacher_turn"):
            require(not any(event[k] for k in ("units", "queues", "captures")), "change on reporting boundary")
            continue
        allowed = {"gold_faith_0", "gold_faith_1", "seat_clock"}
        if event["index"] is not None:
            allowed.update(("offered_prefix", "ambiguous_label"))
            require(not settings["auto_single"] or event["prefix_len"] > 1, "indexed automatic singleton")
        require(fields(event).keys() <= allowed, "unexpected menu attachment")
        if event["status"] == "ai_batch" or event["refused"]:
            continue
        action = event["action"]
        if (settings["cap"] is not None and event["order_offset"] >= settings["cap"]
                and action == {"type": "end_turn"}
                and (event["prefix_len"] == 1 or event["source"] == "automatic" and settings["auto_single"])):
            caps += 1
        # json!(event) sorts object keys. Hash a fresh action in Rust
        # declaration order, including automatic and fallback submissions.
        restored = receipts._replay_action(action)
        log = boundary.log_after(event["before"]["log"], [[event["seat"], restored]])
        require(same(action, restored) and log == event["after"]["log"], "menu order disagrees with successful log")
    require(caps == row["ttm_detail"]["caps"], "unaccounted forced ends")


def _group(cases, schedule, fixed, variants):
    counts = Counter()
    for case, (seat, (name, opp, rep)) in zip(cases, product(range(2), schedule), strict=True):
        require(isinstance(case, dict) and case.keys() == {"row", "events"}
                and isinstance(case["events"], list), "expected an engineering pair")
        row, events = case["row"], case["events"]
        key, origin, control, path = fixed[seat, opp, rep]
        settings = variants[name]
        mode = settings.get("mode", "U")
        design = dict(variant=name, executor=mode, arms=["N", mode])
        screen_shards._check_outcome(key, row, "engineering-fixture", design)
        screen_shards._check_events(key, row, events)
        native, played = events[:_NATIVE_EVENTS], events[_NATIVE_EVENTS:]
        require(same(row["native"], control) and receipts._commitments(row, native) == (origin, path),
                f"unmatched native control for {name} seat {seat} {opp} replicate {rep}")
        if mode == "U":
            require(len(played) == _NATIVE_EVENTS and played[-1]["end_cause"] == "turn_cap",
                    "expected a three-turn engineering replay")
            replay_receipts.validate_pair(row, settings, events)
            receipts._batches(row, "ttm", played)
            receipts._replay_logs(row, played)
        else:
            _menu(case, played, settings)
        receipts._terminal(row, "ttm", mode, played)
        counts.update(cases=1, events=len(events), decisions=row["coverage"]["decisions"],
                      replans=row["ttm_detail"]["replans"])
    return dict(counts)


def verify(menu_cases, replay_cases, controls, *, clocked=False):
    """Check all 12 menu and 10 replay cases in producer order against six raw N records.

    The caller authenticates the three sources and the independence of the controls.
    Menu decisions count offered indices. Replay decisions count attempted orders.
    Archived panels have no seat clocks. Set clocked=True for a complete panel
    with a final seat_clock resource on every playing event in both arms.
    """
    require(type(clocked) is bool, "expected a boolean engineering clock mode")
    require(all(isinstance(rows, list) and len(rows) == size for rows, size in
                ((menu_cases, 12), (replay_cases, 10), (controls, 6))), "incomplete engineering panel")
    try:
        fixed, paths = _controls(controls, clocked)
        variants = interventions.contrast_plan()["variants"]
        menu = _group(menu_cases, _MENU_SCHEDULE, fixed, variants)
        replay = _group(replay_cases, _REPLAY_SCHEDULE, fixed, variants)
        return dict(controls=len(fixed), pairs=menu["cases"] + replay["cases"],
                    menu=menu, replay=replay, native_paths=paths)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as error:
        raise ValueError("malformed engineering pair or control") from error
