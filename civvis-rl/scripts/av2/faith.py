"""Read the two exploratory turn-137 interventions. No game or learner access."""
import math
import re

from . import baseline, causes
from .causes import fields, require, same, uint


# Task 24's four retained records. The two orders are separated by other
# proposals. Matching only the seat, turn or unit kind would mix them up.
ARCHIVED = {
    (16,28): dict(city=16, actor=128, target=[5,9]),
    (31,35): dict(city=41, actor=130, target=[1,7]),
}
REFUSAL = "faith cannot purchase that unit"
GOVERNMENT = dict(type="government",government="theocracy")
# Both the C study and the staged fixture use EnvConfig::micro_duel().
# These wire positions are CIVVIS axial (q,r), before tensor conversion.
WIDTH, HEIGHT = 28, 18


def _stamp(value):
    require(all(re.fullmatch("fnv1a64:[0-9a-f]{16}",value[k]) for k in ("game","log")),
            "invalid local intervention fingerprint")
    return {k:value[k] for k in ("game","log")}


def _amount(n):
    return type(n) in (int,float) and math.isfinite(n) and n >= 0


def _applied(start, end):
    before, after = _stamp(start), _stamp(end)
    return all(before[key] != after[key] for key in before)


def _tiles(tiles):
    require(isinstance(tiles,list) and all(isinstance(p,list) and len(p)==2
            and all(type(x) is int for x in p)
            and 0 <= p[1] < HEIGHT and 0 <= p[0] + p[1] // 2 < WIDTH
            for p in tiles), "invalid objective position")
    return [tuple(p) for p in tiles]


def _neighbor(origin, destination):
    """CIVVIS hex::wdistance on the east-west cylinder."""
    dq, dr = destination[0] - origin[0], destination[1] - origin[1]
    return any(max(abs(q), abs(dr), abs(q + dr)) == 1 for q in (dq, dq - WIDTH, dq + WIDTH))


def faith_support(probe):
    """Credit only the exact transition on disposable, same-prefix forks.

    A local intervention can succeed even if the menu hides an action. Raw
    player-view offers are distinct from actual learner indices and from
    sufficient population support on future tasks.
    """
    return _support(probe, seat=1, turn=137)


def _support(probe, *, seat, turn):
    before, adoption, buy = (probe[k] for k in ("control","adoption","enabled"))
    request = probe["buy"]
    require(probe["schema"] == "task29.faith/1" and same([probe["seat"],probe["turn"]],[seat,turn])
            and same(adoption["action"],GOVERNMENT) and uint(request["city"])
            and same(request,dict(type="buy",unit="pikeman",formation=0,currency="faith",city=request["city"])),
            "unmatched faith intervention")
    require(_stamp(before["before"]) == _stamp(adoption["before"])
            and _stamp(adoption["after"]) == _stamp(buy["before"]), "detached government branch")
    # This particular unit has no strategic resource cost on the pinned rules.
    # The control's exact refusal rules out alternate building permission.
    refusal = (before["government"] == "oligarchy" and before["error"] == REFUSAL
               and before["quote"] is None and before["births"] == []
               and _amount(before["paid"]) and before["paid"] == 0 and before["before"] == before["after"])
    government = (adoption["first"] is True and adoption["error"] is None
                  and _applied(adoption["before"], adoption["after"]) and buy["government"] == "theocracy"
                  and same(before["queue"], buy["queue"])
                  and all(same(s["anarchy"],0) and s["tech"] is True and s["civic"] is True
                          and s["trainable"] is True for s in (before,buy)))
    funded = (buy["error"] is None and _applied(buy["before"], buy["after"])
              and all(_amount(buy[k]) for k in ("quote","paid","faith"))
              and _amount(before["faith"]) and buy["faith"] == before["faith"]
              and 0 < buy["quote"] <= buy["faith"] and math.isclose(buy["quote"],buy["paid"],rel_tol=0,abs_tol=1e-8)
              and all(s[k] is None for s in (before,buy) for k in ("resource","stock","remaining_stock")))
    born = buy["births"][0] if len(buy["births"]) == 1 else None
    identified = (born is not None and uint(born["id"]) and same(born["owner"],probe["seat"])
                  and born["kind"] == "pikeman" and same(born["formation"],0)
                  and same(before["center"],buy["center"]) and same(born["pos"],buy["center"]))
    enabled = refusal and government and funded and identified
    trial = probe["deploy"]
    deployed = choices = False
    if trial is not None:
        require(_stamp(trial["before"]) == _stamp(buy["after"]), "detached deployment")
        hills, flat, [origin] = _tiles(trial["hills"]), _tiles(trial["flat"]), _tiles([trial["from"]])
        require(hills==sorted(set(hills)) and flat==sorted(set(flat)) and not set(hills).intersection(flat)
                and all(_neighbor(origin,p) for p in hills+flat),"contradictory objectives")
        choices = (adoption["visible_offer"] is True and before["visible_offer"] is False
                   and buy["visible_offer"] is True and bool(hills and flat))
        move = trial["attempt"]
        if enabled and move is not None and hills:
            deployed = (same(born["id"],trial["actor"]) and same(born["pos"],origin)
                        and _amount(born["moves"]) and born["moves"] > 0
                        and same(move["action"],dict(type="move",unit=born["id"],to=hills[0]))
                        and move["initially_empty"] is True and move["error"] is None
                        and same(move["position"],hills[0])
                        and _applied(trial["before"], move["after"]))
    return dict(refused_without_adoption=refusal, first_adoption=government, paid=funded,
                born=born["id"] if identified else None, enabled=enabled, deployed=deployed,
                visible_choices=choices, promotion="HOLD")


def _negative(record, positive, faith):
    """Keep the city and prerequisites fixed through a successful government change."""
    start, adoption, end = (record[k] for k in ("control", "adoption", "enabled"))
    fixed = ("tech", "civic", "trainable", "center", "queue", "resource", "stock", "remaining_stock")
    return (same(record["buy"], positive["buy"]) and record["deploy"] is None
            and start["government"] == "oligarchy" and same(start["anarchy"], 0)
            and start["visible_offer"] is False and adoption["visible_offer"] is True
            and adoption["error"] is None and _applied(adoption["before"], adoption["after"])
            and all(same(s[k], positive["control"][k]) for s in (start,end) for k in fixed)
            and all(_amount(s["faith"]) and s["faith"] == faith for s in (start,end))
            and end["visible_offer"] is False and end["births"] == [] and same(end["before"],end["after"])
            and _amount(end["paid"]) and end["paid"] == 0)


def check_continuations(text):
    """Verify all 18 ordered L/V fixture outcomes, independently of the Rust counters.

    Every branch adopts and ends. A refusal consumes one decision. Only a
    successful purchase adds a debit and a movement. The Rust fixture checks
    the shared prefix, actor, cost and arrival before emitting these results.
    """
    markers = ("av2_faith_continuation", "av2_faith_legacy")
    lines = iter(line for line in text.splitlines() if line.startswith(markers))
    rows = []
    for faith in ("Offered", "Omitted", "Refused"):
        success = faith == "Offered"
        movement = "applied" if success else "unoffered"
        for gold in (False, True):
            key = f"{faith} gold={str(gold).lower()}"
            recovered = not success and gold
            base = 2 + int(faith == "Refused") + 2 * int(success)
            extra = base + 2 * int(recovered)
            for budget, count in enumerate((base, extra)):
                retry = recovered and budget == 1
                expected = (f"av2_faith_continuation {key} extra={budget} decisions={count} "
                            f"recovered={int(retry)} deployed={str(success or retry).lower()}")
                require(next(lines, None) == expected, f"invalid V{budget} continuation for {key}")
            legacy = (f"av2_faith_legacy {key} decisions={base} movement={movement} "
                      f"deployed={str(success).lower()}")
            require(next(lines, None) == legacy, f"invalid L continuation for {key}")
            rows.append(dict(faith=faith, gold=gold, recovered=recovered,
                             decisions=dict(L=base, V0=base, V1=extra)))
    require(next(lines, None) is None, "additional continuation evidence")
    return rows


def engineering_fixture(root, *, continuations=False):
    """Smoke-test the wire format only. The Task 28 guard owns test custody."""
    log = root / "tests/av2_executor.log"
    receipt = causes.read(root / "tests/av2_executor-actual.json")
    require(same(receipt["exit"], 0) and receipt["log_sha256"] == causes.sha(log),
            "failed or changed engineering run")
    marker = "av2_faith fixture "
    text = log.read_text()
    lines = [line.removeprefix(marker) for line in text.splitlines() if line.startswith(marker)]
    require(len(lines) == 1, "missing or repeated engineering intervention")
    records = causes.decode(lines[0])
    positive, repeat, poor = records
    success, repeated, unfunded = [_support(p, seat=0, turn=1) for p in records]
    require(success["deployed"] and success["visible_choices"]
            and repeated["refused_without_adoption"] and unfunded["refused_without_adoption"]
            and _negative(repeat, positive, positive["control"]["faith"]) and _negative(poor, positive, 0)
            and repeat["adoption"]["first"] is False and uint(repeat["enabled"]["anarchy"])
            and repeat["enabled"]["anarchy"] > 0 and repeat["enabled"]["government"] is None
            and repeat["enabled"]["error"] == REFUSAL and repeat["enabled"]["quote"] is None
            and poor["enabled"]["error"] == "cannot afford"
            and same(poor["enabled"]["quote"], positive["enabled"]["quote"])
            and unfunded["first_adoption"] and not repeated["enabled"] and not unfunded["enabled"],
            "inconsistent staged purchase controls")
    result = dict(scope="engineering", log_sha256=receipt["log_sha256"], promotion="HOLD",
                  positive=success, repeat=repeated, unfunded=unfunded)
    if continuations:
        result["continuations"] = check_continuations(text)
    return result


def anchors():
    for (offset,tail), order in ARCHIVED.items():
        yield (dict(type="buy",city=order["city"],unit="pikeman",currency="faith",formation=0), offset,
               dict(type="attack",unit=order["actor"],target=order["target"]),tail)


def check_archive(path):
    require(causes.sha(path)==baseline.TRACE_EVENTS_SHA,"unreviewed turn-137 trace")
    events = {e["offset"]:e for e in causes.lines(path)}
    for buy,offset,attack,tail in anchors():
        original, followup = events[offset],events[tail]
        require(same(original["request"],buy) and same(followup["request"],attack)
                and same(original["projected_births"],[attack["unit"]])
                and same(original["actual_probe"],dict(Err=REFUSAL)) and followup["actual_actor_present"] is False
                and all(e["projected_government"]=="theocracy" and e["actual_government"]=="oligarchy"
                        and e["actual_turn"]==137 and e["offered"] is False for e in (original,followup)),
                "different historical faith control")


def local_trials(events):
    retained = [e for e in events if e["status"]=="request" and e["turn"]==137
                and e["order_offset"] in {16,28,31,35}]
    require([e["order_offset"] for e in retained]==[16,28,31,35] and len({e["plan"] for e in retained})==1
            and all(e["seat"]==1 and e["prefix_len"]>0 and e["index"] is None
                    and (e["full_rank"] is None or e["full_rank"] >= e["prefix_len"]) for e in retained),
            "missing or inconsistent turn-137 witnesses")
    results = []
    for (buy,offset,attack,tail), event, followup in zip(anchors(),retained[::2],retained[1::2],strict=True):
        data = fields(event)
        projection, probe = data.get("faith_probe",(None,None))
        require(isinstance(probe,dict) and same(buy,event["action"]) and same(buy,probe["buy"])
                and same(attack,followup["action"]) and fields(followup,"units")["actor"][0] is None
                and same(projection,dict(projected_government="theocracy",projected_births=[attack["unit"]],
                                         reconstructed=True)), "wrong turn-137 shadow buy or attack")
        plain = probe["control"]
        require(_stamp(event["before"]) == _stamp(plain["before"])
                and data["clone_apply"][1]["real"]["error"] == plain["error"] == REFUSAL
                and plain["government"] == "oligarchy" and plain["before"] == plain["after"],
                "detached turn-137 control")
        results.append(dict(offset=offset,attack_offset=tail,projected_birth=attack["unit"],
                            result=faith_support(probe),evidence=probe))
    return results


def report(root):
    """Reread all verified M shards, keeping clearance separate from local support."""
    slot = (10028,1,"fog")
    chain = causes.report(root,slot)
    require(causes.case(chain["key"])==slot and chain["arm"]=="M","unpaired historical case")
    observed = dict(coverage=chain["coverage"],ttm_detail=dict(counters=chain["counters"]))
    events = chain["events"]
    require(not causes.historical_difference(observed,events[-1]["after"],causes.historical_m()[slot]),
            "historical terminal or melee drift")
    rows = local_trials(events)
    return dict(schema="task29.faith-report/1",key=chain["key"],run_sha256=chain["run_sha256"],
                trace_sha256=baseline.TRACE_EVENTS_SHA,promotion="HOLD", confirmation="HOLD",
                scope="Two local interventions on one development game. No learner or population claim.",
                supported=sum(t["result"]["deployed"] and t["result"]["visible_choices"] for t in rows),
                trials=rows)
