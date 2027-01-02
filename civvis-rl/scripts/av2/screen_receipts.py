"""Check one closed Screen1 pair offline. This grants no constructor or map authority."""
from hashlib import sha256
from math import isfinite, modf
from sys import float_info

from . import boundary, causes, continuations, execution, interventions, replay_receipts, screen_cadence, screen_shards, trajectories, turn_receipts
from .causes import require, same


_PURCHASES = {"buy", "buy_building", "buy_district", "buy_plot"}


# Played::receipt goes through serde_json::Value, losing the original order
# of struct fields. The pinned CIVVIS game.rs Action, Item and DealItems have
# one declaration order per set of fields. Single-field payloads are trivial.
_LAYOUTS = {frozenset(fields.split()): fields.split() for fields in (
    "unit to", "unit other", "unit target", "unit improvement", "from to product",
    "unit city", "city item", "city unit formation currency", "city building currency",
    "city district pos currency", "city pos cost", "player casus_belli", "player target",
    "player promise", "player gold", "player give_gold request_gold open_borders friendship peace alliance",
    "player offer request", "resolution choice votes", "spy city", "spy mission target",
    "spy promotion", "unit promotion", "unit with", "kind currency", "governor city",
    "governor promotion", "follower founder", "unit target_unit", "unit belief",
    "city target", "city target thermonuclear", "site ore", "city source target",
    "unit formation", "district pos", "wonder pos", "repair pos",
    "gold gold_per_turn diplomatic_favor resources great_works captured_spies cities open_borders",
)}


def _replay_action(action):
    def ordered(obj):
        if len(obj) <= 1:
            return obj
        return {k: obj[k] for k in _LAYOUTS[frozenset(obj)]}

    payload = action.copy()
    tag = payload.pop("type")
    for field in ("item", "offer", "request"):
        if field in payload:
            payload[field] = ordered(payload[field])
    return {"type": tag, **ordered(payload)}


def _replay_logs(row, played):
    """Check the teacher's full proposal, actual successes and separate fallback."""
    seat = row["key"]["seat"]
    total = row["ttm_detail"]["counters"]["successful_orders"]
    purchased = False
    for i, event in enumerate(played[:-1]):
        if event["source"] != "proposal":
            continue
        batch = event["resources"][0]["after"]
        before = event["before"]["log"]
        proposed = [[seat, _replay_action(r["requested"])] for r in batch["requests"]]
        applied = [[seat, _replay_action(x["action"])] for r in batch["requests"]
                   for x in r["attempts"] if x["error"] is None]
        purchased |= any(action["type"] in _PURCHASES for _, action in applied)
        require(boundary.log_after(before, proposed) == batch["proposal"]["log"]
                and boundary.log_after(before, applied) == batch["after_ai"]["log"],
                "replay proposal or applied orders disagree with log")
        if batch["fallback"]:
            require(boundary.log_after(batch["after_ai"]["log"], [[seat, {"type": "end_turn"}]])
                    == event["after"]["log"], "missing replay fallback")
        if i == len(played) - 2:
            require(batch["after"]["log_len"] == total, "wrong terminal order count")
        else:
            ended = batch["fallback"] or (applied and applied[-1][1]["type"] == "end_turn")
            require(ended and batch["after"]["log_len"] < total, "missing intervening opponent")
    # U has batch fingerprints but lacks individual balance deltas.
    require(purchased or row["ttm_detail"]["spend"][0] == 0, "replay spend without a purchase")


def _treatment(run, spec, key, row):
    """The caller authenticates the manifests. Bind this use to the actual treatment."""
    continuations._check_key(key)
    design = spec["design"]
    plan = continuations._design()
    treatment = plan["variants"][design["variant"]]
    mode = treatment.get("mode", "U")
    settings = dict(contrast_sha256=plan["design_sha256"], intervention_diagnostics=1, treatment=treatment)
    if mode != "U":
        settings["teacher"] = {k: treatment[k] for k in ("mode", "extra", "fresh_per_turn")}
    cfg = design["config"]
    teacher = "Advanced" if mode == "U" else "Learner"
    # The design is teacher-first. CaseKey::config later swaps seats and
    # supplies the per-replicate salt. Null menu bounds use the u32 sentinel.
    width = treatment.get("k", 512) or 2**32 - 1
    cap = treatment.get("cap", 64) or 2**32 - 1
    require(causes.digest(spec) == run and spec["schema"] == "av2.run/1" and spec["command"] == "interventions"
            and any(same(seed, key["seed"]) for seed in spec["seeds"])
            and design["study"] == "screen1" and same(design["modes"], [True])
            and design["profile"] == treatment["profile"] and design["executor"] == mode
            and design["arms"] == ["N", mode] and same(design["settings"], settings)
            and cfg["seats"] == [teacher, key["opp"], "Basic"] and same(cfg["max_turns"], key["max_turns"])
            and cfg["opponents_fog_honest"] is True and same(cfg["opponent_seed_salt"], 0)
            and same([cfg["k_max"], cfg["order_cap"]], [width, cap]),
            "unregistered Screen1 treatment or matchup")
    screen_shards._check_outcome(key, row, run, design)
    return treatment


def _batches(row, side, events):
    """Additional checks after replay_receipts has joined the ordered judge batches."""
    detail = row[side + "_detail"]
    counters = detail["counters"]
    n = len(events) - 1
    if side == "native":
        probe = "teacher_probe_uses_player_observation"
        require(counters.keys() == replay_receipts.OBSERVER | {probe} and counters[probe] == 1
                and detail["branching"] == [] and not (detail["caps"] or detail["overflows"] or detail["replans"]),
                "invalid native observer or menu evidence")
    require(counters["ai_fallbacks"] <= n <= counters["successful_orders"]
            and detail["spend"] == [counters[role+"_gold_milli"] + counters[role+"_faith_milli"]
                                    for role in ("teacher", "opponent")], "invalid batch totals or spend")
    end = events[-1]
    # The trace already checked the last seat and possible turn wrap.
    require(end["end_cause"] == "turn_cap" or end["before"] == end["after"], "wrong terminal finalizer")
    for event in events[:-1]:
        require(turn_receipts._stamp(event["before"]) and turn_receipts._stamp(event["after"])
                and event["before"]["log"] != event["after"]["log"], "invalid batch or missing log progress")


def _debit(before, after):
    # Match native::Economy::debits. Rust rounds each positive f64 debit
    # independently, with halves away from zero. Python round ties to even.
    amount = max(0., float(before) - float(after)) * 1000.
    require(isfinite(amount) and amount < 2**64, "out-of-range purchase debit")
    fraction, whole = modf(amount)
    return int(whole) + int(fraction >= 0.5)


def _menu_spend(played, seat, detail):
    """The teacher's orders are explicit. Opponent AI batches expose only net changes."""
    field = f"gold_faith_{seat}"
    previous = None
    charges = []
    for event in played:
        change = causes.fields(event).get(field)
        if change is None:
            continue
        before, after = change
        require(all(isinstance(pair, list) and len(pair) == 2
                    and all(type(x) in (int, float) and abs(x) <= float_info.max for x in pair)
                    for pair in change) and before != after and (previous is None or before == previous),
                "invalid or disconnected teacher balances")
        previous = after
        if event["status"] == "ai_batch":
            continue
        require(not event["refused"], "refusal changed teacher balances")
        if event["action"]["type"] in _PURCHASES:
            amount = sum(_debit(a, b) for a, b in zip(before, after))
            charges.append((event["turn"], amount))
    require(sum(cost for _, cost in charges) == detail["spend"][0], "unmatched teacher purchase spend")
    for snap in detail["snapshots"]:
        require(sum(cost for turn, cost in charges if turn <= snap["horizon"]) == snap["spend"][0],
                "teacher purchase spend at wrong horizon")


def _menu(row, events, played, settings):
    turn_receipts.validate_path(row, events, settings)
    interventions.verified_transcript(dict(row=row, events=events))
    execution.summarize([row], settings)
    caps = 0
    for event in played:
        if event["status"] in ("teacher_turn", "terminal"):
            require(not any(event[k] for k in ("units", "queues", "captures")), "change on a reporting boundary")
            continue
        allowed = {"gold_faith_0", "gold_faith_1", "seat_clock"}
        if event["index"] is not None:
            allowed.update(("offered_prefix", "ambiguous_label"))
            require(not settings["auto_single"] or event["prefix_len"] > 1, "indexed automatic singleton")
        require(causes.fields(event).keys() <= allowed, "unexpected executor attachment")
        if event["status"] == "ai_batch":
            require(event["before"]["log"] != event["after"]["log"], "missing opponent batch")
            continue
        # executor::capped_end counts the forced singleton even when submitted
        # automatically. Dead-seat ends have offset zero.
        if (settings["cap"] is not None and event["order_offset"] >= settings["cap"]
                and event["action"] == {"type": "end_turn"}
                and (event["prefix_len"] == 1 or event["source"] == "automatic" and settings["auto_single"])):
            caps += 1
        if not event["refused"]:
            # runner::Files writes Event.action directly, retaining serde field order.
            order = [event["seat"], event["action"]]
            require(boundary.log_after(event["before"]["log"], [order]) == event["after"]["log"],
                    "executor action differs from successful log")
    require(caps == row["ttm_detail"]["caps"], "unaccounted forced ends")
    _menu_spend(played, row["key"]["seat"], row["ttm_detail"])


def _menu_capitals(events, facts):
    """Replay the judge's ownership transitions in original-seat order per batch.

    An AI batch exposes owner deltas but no attack targets. The teacher's
    successful single-order attempts also constrain the military flag.
    """
    capitals = {str(city): owner for owner, city in enumerate(facts["original_capital_id"]) if city is not None}
    transfers = iter(facts["capital_changes"])
    for event in events:
        if not event["captures"]:
            continue
        changes = causes.fields(event, "captures")
        for city, owner in capitals.items():
            if city not in changes:
                continue
            before, after = changes[city]
            require(all(value is None or isinstance(value, list) and len(value) == 2
                        and type(value[0]) is int and 0 <= value[0] < 3 for value in (before, after))
                    and before != after and not event["refused"], "invalid capital owner evidence")
            require(before is None or before[0] == owner, "disconnected capital owner")
            if after is None or after[0] == owner:
                continue
            transfer = next(transfers, None)
            require(transfer and transfer["city"] == int(city) and transfer["from"] == owner
                    and transfer["to"] == after[0], "capital transfer differs from the event")
            capitals[city] = after[0]
            if event["status"] == "ai_batch":
                require(not transfer["military"] or event["seat"] == after[0],
                        "military transfer to a nonacting seat")
            else:
                action = event["action"]
                military = event["seat"] == after[0] and (action["type"] == "attack"
                        or action["type"] in ("keep_city", "raze_city") and action["city"] == int(city))
                require(transfer["military"] == military, "military transfer differs from the order")
    require(next(transfers, None) is None, "capital transfer without an owner change")


def _terminal(row, side, arm, events):
    # The generic replay reader also handles pre-clock engineering archives.
    # A Screen1 receipt must never fall back to their two-major cadence.
    if row["key"]["study"] == "screen1":
        require(screen_cadence.clock(events[0]) is not None, "missing Screen1 seat clock")
    end = events[-2] if events[-1]["status"] == "teacher_turn" else events[-1]
    result = continuations._outcome(row, side, arm, end)
    capped = result["end_cause"] == "turn_cap"
    summary = result["summary"]
    facts = causes.validate_capital_verdict(summary, result["military_provenance"], row["key"]["seat"])
    if arm not in ("N", "U"):
        _menu_capitals(events, facts)
    # A wrap that itself finishes the game skips the previous turn's live
    # snapshot. A later finish during the incoming turn leaves it intact.
    last = next((e["turn"] for e in reversed(events) if e["status"] not in ("terminal", "teacher_turn")), None)
    require(last is not None, "missing gameplay before terminal")
    for snap in row[side + "_detail"]["snapshots"]:
        require(snap["terminal"] is (snap["horizon"] >= last), "terminal carry differs from last batch")
    require(result["victory_type"] == ("draw" if capped else "domination")
            and (summary["winner"] is None) == capped
            and (not capped or summary["verdict"] == (2 if result["alive"][0] else 1)),
            "terminal outcome disagrees with end cause")
    return result


def _commitments(row, events):
    stable = {k: v for k, v in row["native_detail"].items() if k not in ("cpu_ns", "wall_ns")}
    origin = sha256(causes.compact(events[0]["before"], sort=True)).hexdigest()
    path = sha256(causes.compact([row["native"], stable, events], sort=True)).hexdigest()
    return origin, path


def native_control(record):
    """Validate one separately generated N history. The caller fixes its source and key."""
    require(record.keys() == {"key", "native", "native_detail", "events"},
            "expected a native-only control")
    key, events = record["key"], record["events"]
    trajectories._validate_arm(record, "native", key["max_turns"])
    screen_shards._check_arm(key, record, "native", "N")
    require(isinstance(events, list) and events, "missing native path")
    for event in events:
        screen_shards._check_envelope(event)
    replay_receipts._trace(record, events, "N", "native", [])
    _batches(record, "native", events)
    _terminal(record, "native", "N", events)
    require(events[0]["before"]["log"] == "fnv1a64:0000000000000000", "nonempty native reset log")
    origin, path = _commitments(record, events)
    return key, origin, record["native"], path


def verify(run, spec, use, row, events):
    """Return two SHA-256 commitments and scalar receipt counts for one pair.

    Pass the authenticated run ID and RunSpec, then the three values yielded by
    screen_shards.iter_shard in their original order. The caller exhausts that
    iterator and checks the commitments against independent controls per CaseKey.
    Origin commits to the observed reset Digests. The native path commits to
    [summary, detail excluding CPU/wall time, ordered N events] in canonical JSON.
    No event, offer, report or mutable row buffer escapes this call.
    """
    try:
        settings = _treatment(run, spec, use, row)
        split = row["native_detail"]["counters"]["ai_turns"] + 1
        native, played = events[:split], events[split:]
        mode = row["executor"]
        if mode == "U":
            replay_receipts.validate_pair(row, settings, events)
            _batches(row, "ttm", played)
            _replay_logs(row, played)
        else:
            # Both paired_fixture and pair_menu use executor::emit_native. Its
            # N-only envelope is stricter than the treatment's AI transitions.
            replay_receipts._trace(row, native, "N", "native", [])
            _menu(row, events, played, settings)
        _batches(row, "native", native)

        coverage = row["coverage"]
        control = _terminal(row, "native", "N", native)
        trial = _terminal(row, "ttm", mode, played)
        initial = native[0]["before"]
        require(initial["log"] == "fnv1a64:0000000000000000" and initial == played[0]["before"],
                "different reset or nonempty initial log")
        if use["seat"] == 1:
            finished = native[1]["status"] == "terminal"
            require(native[0]["after"] == played[0]["after"] and finished == (played[1]["status"] == "terminal"),
                    "different first opponent batch")
            if finished:
                require(same(control, trial), "different outcomes before the first teacher turn")
        origin, path = _commitments(row, native)
        return dict(origin_sha256=origin, native_path_sha256=path,
                    events=len(events), native_batches=split - 1, teacher_turns=coverage["turns"],
                    decisions=coverage["decisions"], requested=sum(coverage["requested"].values()),
                    covered=sum(coverage["covered"].values()), refusals=len(coverage["refusals"]),
                    replans=row["ttm_detail"]["replans"])
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as error:
        raise ValueError("malformed Screen1 pair") from error
