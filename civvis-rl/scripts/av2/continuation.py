"""One refusal comparison at two earlier decisions and a separate public clock audit."""
import gzip
from hashlib import sha256

from . import accord, birth_steps, choice, deployment as d, earned, settler_steps, war_timing
from .causes import ROOT, decode, require, same

TAG = "av2_continuation case "
CONTROLS = ROOT / "results/action_v2/accord-7cca004/receipts.txt.gz"
ACCORD = "761d5c55018696375577f27e53e88e874c362f2e4a977d5194590ac29aff535c"


def controls():
    raw = gzip.decompress(CONTROLS.read_bytes())
    require(sha256(raw).hexdigest() == ACCORD, "changed Accord controls")
    return [decode(line[len(accord.TAG):]) for line in accord.extract(raw.decode()).splitlines()]


def extract(log):
    lines = [line for line in log.splitlines() if "av2_continuation " in line]
    require(len(lines) == len(d.KEYS) and all(line.startswith(TAG) for line in lines),
            "missing or extra continuation markers")
    return "".join(line + "\n" for line in lines)


def timing(key, observations, search):
    """Classify every passive decision before selecting proposal rows. No log or dates enter classify."""
    choices = war_timing.classify(key["seat"], observations)
    if search is None:
        require(not choices, "observations on an excluded history")
        return []
    path = [dict(state=search["origin"], frame=None), *search["observations"]]
    result = []
    first = None
    for obs, estimate, prior in zip(observations, choices, path, strict=True):
        state = prior["state"]
        require(same([obs["turn"], obs["view"]], [state["turn"], state["view"]]),
                "timing observation detached from public view")
        if not obs["at_war"] or not all(obs["alive"]):
            first = None
        elif first is None:
            first = obs["turn"]
        for request in (prior["frame"] or {}).get("requests", []):
            action = request["action"]
            if action["type"] == "propose_deal" and action["peace"]:
                accord._bit(action, key["seat"])
                result.append(dict(key, **estimate, first_seen=first))
    return result


def _stop(ledger, plan, cut):
    """Distinguish the first interruption from where a plan stopped executing."""
    entries = [e for e in ledger if e["plan"] == plan]
    if cut is None or plan != cut[0]:
        return earned.first_break(entries)
    # A missing permissible offer is recorded as cancelled at the guard.
    # Preserve that boundary even though a cancelled tail usually has no effect.
    return next((e for e in entries if e["offset"] > cut[1]
                 and e["status"] not in ("exact", "condition_false", "synthetic")), None)


def _trial(control, trial, key, row, public):
    """The authenticated control, never the treatment, fixes the permitted cut."""
    seat, variant = key["seat"], key["variant"]
    two_births = key == dict(seed=100139, seat=0, branch="blocked", turn=51, variant="V1")
    mask = 7 if two_births else 3
    require((seat == 1 or two_births) and same([trial["mask"], trial["variant"]], [mask, variant])
            and same([control["mask"], control["variant"]], [mask, variant]), "misassigned comparison")
    cuts = [(s["selection"]["plan"], s["selection"]["offset"]) for s in control["steps"]
            if s["refused"] and s["action"]["type"] == "propose_deal" and s["action"]["peace"]]
    require(len(cuts) <= 1, "ambiguous control cut")
    orders = choice._check_frame(row["frame"], row["state"]["gold"])
    out = dict(key)
    for name, run, cut in (("stop", control, None), ("recheck", trial, cuts[0] if cuts else None)):
        base = {k: v for k, v in run.items() if k not in ("mask", "proofs")}
        result = earned._turn(base, row["state"], seat, "expanded", variant, orders, after_peace=cut)
        accord._audit_steps(run, seat, public)
        r = run["report"]
        out[name] = dict(result, commits=r["commits"], rollbacks=r["rollbacks"],
                         prevented=r["prevented"], cancelled=r["cancelled"],
                         forgotten_moves=r["forgotten_moves"], ledger=r["ledger"],
                         refused=sum(s["refused"] for s in run["steps"]),
                         stops=[_stop(r["ledger"], p, cut) for p in range(1, r["plans"] + 1)])
    scorer = birth_steps if two_births else settler_steps
    out["comparison"] = scorer.analyze(control, trial)
    return out


def _forecast(trials):
    passed = []
    for trial in trials:
        turn = trial["turn"]
        hit = turn == 51 or trial["variant"] == "V1"
        result = trial["comparison"]
        paid = [p for p in trial["recheck"]["purchases"] if not p["refused"]]
        ok = (len(paid) == 1 and paid[0]["payment"]["birth"] == (26 if turn == 51 else 27)
              and result["available"] == result["scout_queued"] == result["arrived"] == hit)
        if hit:
            ok = (ok and result["objective"] == [3, 10] and result["birth"] == paid[0]["payment"]["birth"]
                  and result["plan"] == (1 if turn == 51 else 2))
        passed.append(ok)
    return dict(passed=all(passed), by_assignment=passed,
                **{name: sum(t["comparison"][name] for t in trials)
                   for name in ("available", "scout_queued", "arrived")})


def _verify(text):
    require(extract(text) == text, "unrelated or incomplete continuation log")
    trials, proposals, paths = [], [], []
    for line, opening, previous in zip(text.splitlines(), accord.anchors(), controls(), strict=True):
        case = decode(line[len(TAG):])
        d._fields(case, "seed seat branches")
        who = dict(seed=opening["seed"], seat=opening["seat"])
        require(all(same([x["seed"], x["seat"]], list(who.values())) for x in (case, previous))
                and type(case["branches"]) is list, "changed assignment")
        for branch, anchor, old in zip(case["branches"], opening["branches"], previous["branches"], strict=True):
            d._fields(branch, "branch observations trials")
            require(branch["branch"] == anchor["branch"] == old["branch"]
                    and type(branch["trials"]) is list, "changed branch")
            key = dict(who, branch=anchor["branch"])
            search = anchor["search"]
            if search is not None:
                # Check interleaved opponents and any turn-entry automation on
                # the archived path. Orders never enter the timing classifier.
                state = search["origin"]
                for row in search["observations"]:
                    earned.advance(state, row, who["seat"])
                    state = row["state"]
            estimates = timing(key, branch["observations"], search)
            proposals.extend(estimates)
            paths.append(dict(key, excluded=search is None, observations=len(branch["observations"]),
                              frames=sum(r["frame"] is not None for r in search["observations"]) if search else 0,
                              proposals=len(estimates)))
            if (who["seed"], who["seat"]) != (100123, 1):
                require(not branch["trials"], "unexpected treatment")
                continue
            turn = {"blocked": 56, "open": 51}[key["branch"]]
            decision, = old["decisions"]
            row, = [r for r in search["observations"] if r["trials"]]
            require(turn == row["state"]["turn"] == decision["turn"], "changed decision")
            public = {}
            for variant, control, trial in zip(("V0", "V1"), decision["trials"][6:8],
                                               branch["trials"], strict=True):
                trials.append(_trial(control, trial, dict(key, turn=turn, variant=variant), row, public))
    require(len(paths) == 8 and len(proposals) == 56 and len(trials) == 4
            and sum(p["excluded"] for p in paths) == 2 and sum(p["frames"] for p in paths) == 256,
            "incomplete histories")
    return dict(scope="engineering", promotion="HOLD", accord_sha256=ACCORD,
                earned_sha256=accord.COMMITMENT, paths=paths, proposals=proposals,
                trials=trials, forecast=_forecast(trials))


def verify(text):
    """Verify all assigned records. Authenticate the whole log separately."""
    try:
        return _verify(text)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError(f"malformed continuation receipt ({exc})") from exc
