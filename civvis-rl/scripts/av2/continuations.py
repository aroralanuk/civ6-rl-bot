"""Descriptive Task 29 planner comparisons for one audited screen1 key.

The reader owns custody and panel completeness. Use verified_compare for
screen evidence to check every treatment and its turn receipts. This reducer
needs at most four histories. A recovered frame is the executor's accounting
of an exact request or arrival. It does not establish a causal effect.
"""
from functools import lru_cache
from itertools import groupby, pairwise
import re

from . import causes, custody, execution, gates, interventions as iv, replay_receipts, turn_receipts
from .causes import require, same, uint


@lru_cache(maxsize=1)
def _design():
    return iv.contrast_plan()


def controls(variant: str) -> dict[str, str]:
    """Resolve complete settings, including menu, planner budget and memory."""
    variants = _design()["variants"]
    selected = variants.get(variant)
    require(selected and selected.get("mode") in ("R", "V"), "expected a screen1 R/V variant")

    def match(**changes):
        target = dict(selected, **changes)
        [name] = [name for name, settings in variants.items() if settings == target]
        return name

    refs = dict(legacy=match(mode="L", extra=0, fresh_per_turn=False))
    if selected["extra"]:
        refs["zero"] = match(extra=0)
    refs["peer"] = match(mode="V" if selected["mode"] == "R" else "R")
    return refs


def _check_key(key):
    design = _design()
    seed, seat, rep = iv._panel_key(key)
    panel = next(p for p in design["panels"] if p["opp"] == key["opp"])
    salt = custody.random_salt(design["study"], seed, seat, rep) if key["opp"] == "Random" else 0
    require(seed in range(*custody.POLICY["screen"]) and key["study"] == design["study"]
            and key["fog_honest"] is design["fog_honest"] and seat in design["seats"]
            and rep < panel["replicates"] and key["max_turns"] == panel["max_turns"]
            and key["opponent_seed_salt"] == salt, "wrong screen1 key or salt")


def _stamp(value):
    require(isinstance(value, dict) and value.keys() == {"game", "log", "visible"}
            and all(isinstance(v, str) for v in value.values())
            and all(re.fullmatch("fnv1a64:[0-9a-f]{16}", value[k]) for k in ("game", "log"))
            and re.fullmatch("[0-9a-f]{64}", value["visible"]), "invalid boundary digests")
    return value


def _outcome(row, field, arm, end):
    """Bind the final observation and every terminal carry to the same outcome."""
    key, summary, detail = row["key"], row[field], row[field + "_detail"]
    limit = key["max_turns"]
    gates._validate_arm(summary, key["seat"], limit, arm)
    turns = min(limit, summary["turn"])
    require(detail["id"] == arm and same(detail["turns"], turns)
            and same(end["turn"], summary["turn"]) and same(end["seat"], key["seat"])
            and end["end_cause"] == detail["end_cause"] in ("turn_cap", "finished")
            and (end["end_cause"] != "turn_cap" or summary["turn"] == limit + 1)
            and all(isinstance(detail.get(k), str) and detail[k]
                    for k in ("victory_type", "military_provenance"))
            and end.get("error") is None, "detached terminal outcome")
    economy = {k: detail[k] for k in ("alive", "growth", "spend")}
    require(all(isinstance(pair, list) and len(pair) == 2 for pair in economy.values())
            and all(type(x) is bool for x in economy["alive"])
            and all(uint(x) and x < 2**63 for x in economy["growth"])
            and all(uint(x) and x < 2**64 for x in economy["spend"]), "invalid terminal economy")
    carried = dict(economy, **{k: summary[k] for k in ("score", "cities", "power")})
    for h, snap in zip((25, 50, 100, 150, 250), detail["snapshots"], strict=True):
        require(same(snap["horizon"], h) and snap["at_risk"] is (h <= turns)
                and type(snap["terminal"]) is bool and (h < turns or snap["terminal"]),
                "incorrect terminal horizon")
        if snap["terminal"]:
            # The advance from h to h+1 may itself finish the game. In that
            # case Economy::observe takes no live snapshot at h.
            require(h + 1 >= summary["turn"] and all(same(snap[k], v) for k, v in carried.items()),
                    "terminal carry mismatch")
    return dict(summary=summary, **economy, turns=turns, terminal=_stamp(end["after"]),
                end_cause=detail["end_cause"], victory_type=detail["victory_type"],
                military_provenance=detail["military_provenance"])


def _verified_history(case):
    """Verify the physical path even if there are no choices to compare."""
    row, events = case["row"], case["events"]
    settings = _design()["variants"][row["variant"]]
    turn_receipts.validate_path(row, events, settings)
    split = row["native_detail"]["counters"]["ai_turns"] + 1
    replay_receipts._trace(row, events[:split], "N", "native", [])
    execution.summarize([row], settings)
    return iv.verified_transcript(case)


def _read(name, case, key, read_transcript):
    row, events = case["row"], case["events"]
    settings = _design()["variants"][name]
    mode = settings["mode"]
    split = sum(e["arm"] == "N" for e in events)
    native, played = events[:split], events[split:]
    require(row["schema"] == "av2.outcome/1" and row["variant"] == name and row["executor"] == mode
            and same(row["key"], key) and played and all(e["arm"] == mode for e in played),
            "wrong screen1 treatment or arms")
    causes.check_events(key, "N", native)
    require(len(native) >= 2 and same(_stamp(native[0]["before"]), played[0]["before"]),
            "unpaired initial states")
    for batch, following in pairwise(native):
        require(batch["status"] == "ai_batch" and batch["source"] == "ai_log"
                and _stamp(batch["after"]) == following["before"], "disconnected native path")
    if key["seat"] == 1 and played[0]["status"] == "ai_batch":
        require(same(native[0]["after"], played[0]["after"]), "different opening opponent batch")
    opening_finish = key["seat"] == 1 and len(native) == 2 and native[-1]["end_cause"] == "finished"
    no_reports = row["coverage"]["turns"] == 0
    ended_before_teacher = key["seat"] == 1 and len(played) == 2 and played[0]["status"] == "ai_batch"
    require(opening_finish == ended_before_teacher, "different opening finish")
    if opening_finish:
        require(no_reports and played[1]["end_cause"] == "finished"
                and native[0]["before"]["log"] == "fnv1a64:0000000000000000"
                and native[0]["after"]["log"] != native[0]["before"]["log"], "invalid opening finish")
    elif no_reports:
        require(any(e["source"] == "automatic" and e["status"] == "applied" for e in played),
                "missing teacher and automatic orders")
    # A reset can drain several automatic turns. Only an indexed decision
    # creates an executor report following the terminal observation.
    history = _verified_history(case) if no_reports else read_transcript(case)
    end = played[-1 if no_reports else -2]
    require(same(end["before"], end["after"]) and same(end["decision"], row["coverage"]["decisions"])
            and row["ttm_detail"]["replans"] <= settings["extra"] * row["coverage"]["turns"],
            "invalid executor boundary or budget")
    baseline = _outcome(row, "native", "N", native[-1])
    outcome = _outcome(row, "ttm", mode, end)
    if opening_finish:
        require(same(baseline, outcome), "different outcomes before the first teacher turn")
    # All repeated N runs owe the same full path, including the finalizer.
    detail = {k: v for k, v in row["native_detail"].items() if k not in ("cpu_ns", "wall_ns")}
    return history, outcome, baseline, (native, detail, row["native"])


def _matches(left, right):
    return dict(same_summary=same(left["summary"], right["summary"]),
                same_economy=all(same(left[k], right[k]) for k in ("alive", "growth", "spend")),
                same_terminal=same(left["terminal"], right["terminal"]),
                same_outcome=all(same(left[k], right[k]) for k in left if k != "terminal"))


def _actions(proposal):
    return [order["action"] for order in proposal]


def _choice_match(left, right, left_proposal):
    return dict(same_action=same(left["action"], right["action"]),
                same_proposal=same(_actions(left_proposal), _actions(right["proposal"])))


def _choices(left, right):
    split = iv.first_split(left, right)
    # A split *at* a common decision still has a shared pre-state. A state
    # mismatch or a missing choice does not. Never rejoin a diverged history.
    matched = split["decisions"] if split["relation"] == "matched_choices" else split["decision"]
    aligned = matched
    if split["relation"] not in ("unmatched", "matched_choices"):
        aligned += 1
        split.update(_choice_match(split["left"], split["right"], split["left"]["proposal"]))

    def plans(i):
        a, b = left[0][i], right[0][i]
        return a["turn"], a["plan"], b["plan"]

    # Keep every aligned choice offset, but materialize each pair of batches
    # just once even when many consecutive decisions came from the same plan.
    differences = []
    matches = 0
    for (turn, a, b), indices in groupby(range(aligned), plans):
        first = _actions(iv.proposal(left[1], turn, a))
        other = _actions(iv.proposal(right[1], turn, b))
        decisions = list(indices)
        if same(first, other):
            matches += len(decisions)
        else:
            differences.append(dict(turn=turn, decisions=decisions, left_plan=a, right_plan=b,
                                    left=first, right=other))
    return dict(first_split=split, matched_choices=matched, aligned_choices=aligned, proposal_matches=matches,
                proposal_differences=differences)


def verified_compare(variant: str, cases: dict) -> dict:
    """Check attempt ledgers and per-turn budgets on all four arms before comparison."""
    return _compare(variant, cases, _verified_history)


def compare(variant: str, cases: dict) -> dict:
    """Descriptive helper for partial fixtures or previously audited receipts."""
    return _compare(variant, cases, iv.transcript)


def _compare(variant, cases, read_transcript):
    """Read {variant: {"row": outcome, "events": [N and executor events]}}.

    The selected variant is the left side of every choice comparison. A
    matched choice agrees through its result. Aligned choices also include
    the first split if its pre-state still agrees. Proposal matches count
    those aligned choices with identical ordered, non-synthetic actions.
    Outcome equality and final digest equality are reported separately.
    """
    require(variant in cases, "missing selected planner")
    key = cases[variant]["row"]["key"]
    _check_key(key)
    return _paired(variant, cases, key, read_transcript)


def _paired(variant, cases, key, read_transcript):
    """Both readers supply their own verified study key and permitted treatments."""
    refs = controls(variant)
    require(set(cases) == {variant, *refs.values()}, "missing or extra planner continuation")
    selected, actual, native, path = _read(variant, cases[variant], key, read_transcript)
    outcomes = dict(selected=actual, native=native)
    histories, comparisons = {}, {}
    for role, name in refs.items():
        history, outcome, _, other_path = _read(name, cases[name], key, read_transcript)
        require(same(path, other_path), "native path changed between treatments")
        histories[role] = history
        outcomes[role] = outcome
        comparisons[role] = {**_matches(actual, outcome), **_choices(selected, history)}

    records = iv.frames(selected, histories)
    for record in records:
        for role in refs:
            match = record[role]
            if "proposal" in match:
                match.update(_choice_match(record["selection"], match, record["proposal"]))
    result = dict(schema="task29.continuations/1", design_sha256=_design()["design_sha256"],
                  key=key, variant=variant, controls=refs, promotion="HOLD",
                  outcomes=outcomes, comparisons=comparisons, records=records,
                  extra_plans=len(records), recovered=sum(r["recovered"] for r in records))
    if "zero" in refs:
        result["legacy_vs_zero"] = _matches(outcomes["legacy"], outcomes["zero"])
    return result
