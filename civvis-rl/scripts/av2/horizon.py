"""Join the four three-turn founding observations to the actual dispatcher and the published controls."""
from hashlib import sha256
import gzip
from itertools import zip_longest

from . import deployment as d, founding, interventions as iv, refresh_controls, strike, turn_receipts
from .causes import ROOT, decode, require, same, uint

TAG = "av2_horizon case "
LONG = ROOT / "results/action_v2/retry-da0c0c9/founding.txt.gz"
LONG_SHA = "dd769f39afd4feaaebd571c876fb3dd66d806cda667a72da1fd2756394cd7b95"
VARIANT = "M-V-0-checkpoint"


def _previous():
    raw = LONG.read_bytes()
    require(sha256(raw).hexdigest() == LONG_SHA, "wrong 250-turn controls")
    text = gzip.decompress(raw).decode()
    founding.verify(text)
    return [decode(line[len(founding.TAG):])["evidence"] for line in text.splitlines()]


def _prefix(case):
    choices, reports = iv.verified_transcript(case)
    path, batches = [], []
    for event in choices:
        batches.append(event["automatic_before"])
        path.append({name: event[name] for name in
                     ("turn", "action", "index", "prefix_len", "source", "before", "after")})
        path[-1]["menu"] = iv.menu(event)
        if event["action"]["type"] == "found_city":
            require(event["refused"] is False, "founding refused")
            settler, = [e["before"] for e in event["units"]
                        if e["field"] == str(event["action"]["unit"]) and e["after"] is None]
            city, = event["captures"]
            seat = event["key"]["seat"]
            require(settler["type"] == "settler" and settler["owner"] == seat
                    and same(city["after"], [seat, None]) and city["before"] is None
                    and same(event["queues"], [dict(field=city["field"], before=None, after=[])]),
                    "missing dispatcher founding")
            return path, batches, reports[event["turn"]], (int(city["field"]), settler["pos"])
    raise ValueError("no founding on the live history")


def _first(live, reference):
    return next((i for i, (a, b) in enumerate(zip_longest(live, reference)) if not same(a, b)), None)


def _wrap(w, step, previous):
    d._fields(w, "before actual replay long_before long_after normalized meteor")
    require(step["source"] == "fallback" and step["action"] == {"type": "end_turn"},
            "not the submitted first close")
    stamps = dict(before=step["before"], actual=step["after"], replay=step["after"],
                  long_before=previous["before"], long_after=previous["after"],
                  normalized=previous["at_three"][1])
    for name, state in w.items():
        d._fields(state, "cap seat turn stamp strikes sites")
        start = name in ("before", "long_before")
        cap = 250 if name.startswith("long_") else 3
        require(same([state["cap"], state["turn"], state["seat"]],
                     [cap, 1 if start else 2, int(start)]) and uint(state["strikes"])
                and turn_receipts._stamp(state["stamp"]), "invalid first wrap")
        if name in stamps:
            require(same(state["stamp"], stamps[name]), "wrong replay endpoint")
        require(type(state["sites"]) is list and all(map(strike.position, state["sites"])),
                "invalid axial coordinates")
        coords = list(map(tuple, state["sites"]))
        require(coords == sorted(set(coords)) and len(coords) <= state["strikes"], "invalid meteor sites")
    before, actual, normalized, meteor = (w[k] for k in ("before", "actual", "normalized", "meteor"))
    require(same(actual, w["replay"]) and same(before["stamp"], previous["at_three"][0])
            and before["strikes"] == w["long_before"]["strikes"] == 0
            and normalized["strikes"] == w["long_after"]["strikes"]
            and normalized["sites"] == w["long_after"]["sites"]
            and meteor["stamp"]["log"] == actual["stamp"]["log"] == normalized["stamp"]["log"]
            and meteor["strikes"] == actual["strikes"], "not a matched wrap intervention")
    long_sites, short_sites, restored = (set(map(tuple, x["sites"])) for x in (normalized, actual, meteor))
    require(long_sites <= restored <= long_sites | short_sites, "changed an unrelated site")
    if meteor["strikes"] == normalized["strikes"] and restored == long_sites:
        require(same(meteor, normalized), "no intervention but the resulting state changed")
    extra = sorted(short_sites - long_sites)
    residual = [k for k in ("game", "visible") if meteor["stamp"][k] != actual["stamp"][k]]
    forecast = (actual["strikes"] == normalized["strikes"] + 1 and len(extra) == 1
                and not long_sites and actual["stamp"]["game"] != normalized["stamp"]["game"])
    return dict(forecast=forecast, extra_sites=list(map(list, extra)), residual=residual,
                sufficient=forecast and restored == short_sites and not residual, states=w)


def _prediction(seed, seat, score):
    if seed == 100123:
        location, name = [([14, 7], "antiquity_site"), ([4, 8], "aluminum")][seat]
        return ([(r["pos"], r["name"]) for r in score["resources"]] == [(location, name)]
                and score["native"] == score["cleared"] == score["model"] == score["projected"] == 5 + seat
                and score["correction"] == score["remaining"] == 0 and not score["isolated"])
    coal, alternative = [([3, 9], [2, 9]), ([19, 7], [20, 7])][seat]
    return (score["forecast"] and score["isolated"] == [coal]
            and any(r["pos"] == coal and r["name"] == "coal" for r in score["resources"])
            and [pos for pos, _ in score["native_ledger"]["tiles"]] == [coal]
            and [pos for pos, _ in score["cleared_ledger"]["tiles"]] == [alternative])


def verify(text, cases):
    """Authenticate the added evidence against already-audited dispatcher cases."""
    require(type(text) is str and text.endswith("\n"), "unterminated horizon record")
    old = refresh_controls._release()
    rows, wrap = [], None
    try:
        for line, (key, initial, site), prior, expected in zip(
                text[:-1].split("\n"), founding._paths(), _previous(), d.KEYS, strict=True):
            require(line.startswith(TAG + "{") and line.endswith("}"), "unexpected horizon material")
            record = decode(line[len(TAG):])
            d._fields(record, "seed seat max_turns evidence wrap")
            require(key == expected and same([record["seed"], record["seat"], record["max_turns"]],
                                             [*key, 3]), "wrong three-turn assignment")
            ev = record["evidence"]
            d._fields(ev, "path panels closing rollbacks commits")
            k = (VARIANT, *key)
            live, batches, report, current_site = _prefix(cases[k])
            ref, reference_batches, _, original_site = _prefix(old[k])
            require(same(ref, initial) and same(original_site, site), "historical controls disagree")
            require(same(ev["path"], live) and same([ev["closing"], ev["rollbacks"], ev["commits"]],
                    [report["ledger"], report["rollbacks"], report["commits"]]), "unmatched dispatcher evidence")
            require(same([ev["rollbacks"], ev["commits"]], [1, 0]), "changed checkpoint veto")
            score = founding._score(ev["panels"], site=current_site)
            first = _first(live, initial)
            ai_first = _first(batches, reference_batches)
            matched = first is None and ai_first is None and same(current_site, site)
            if key == (100123, 1):
                wrap = _wrap(record["wrap"], live[3], prior["path"][3])
            else:
                require(record["wrap"] is None, "unassigned replay")
            rows.append(dict(seed=key[0], seat=key[1], turn=live[-1]["turn"], matched=matched,
                             first_difference=first, first_automatic_difference=ai_first,
                             ai_batches=sum(e["source"] == "ai_log" for group in batches for e in group),
                             decisions=len(live), offers=sum(len(e["menu"]) for e in live),
                             closing=ev["closing"][-1]["status"], same_panels=same(ev["panels"], prior["panels"]),
                             prediction=matched and _prediction(*key, score), **score))
        return dict(scope="engineering", promotion="HOLD", rows=rows, wrap=wrap,
                    founding_forecast=all(row["prediction"] for row in rows))
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError(f"malformed three-turn evidence ({exc})") from exc
