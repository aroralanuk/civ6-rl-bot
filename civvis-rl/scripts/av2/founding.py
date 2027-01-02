"""Check four observed founding paths and the diagnostic city-yield intervention."""
import gzip
from hashlib import sha256
from math import isclose, isfinite

from . import deployment as d, turn_receipts
from .causes import ROOT, decode, same, require, uint

TAG = "av2_founding case "
HISTORY = ROOT / "tests/fixtures/av2_founding_m.jsonl.gz"
COMMITMENT = "75117ee4912b25e3fd5d9539d7551a2a7b88c1e88d769a320612a03222ecbbd7"
YIELDS = "food production culture gold science faith"


def extract(log):
    lines = [line for line in log.splitlines() if "av2_founding " in line]
    require(len(lines) == 4 and all(line.startswith(TAG) for line in lines), "missing or extra founding records")
    return "".join(line + "\n" for line in lines)


def _pos(pos):
    require(type(pos) is list and len(pos) == 2 and all(map(uint, pos)), "invalid owned position")
    return tuple(pos)


def _yields(row):
    d._fields(row, YIELDS)
    require(all(type(v) in (int, float) and isfinite(v) for v in row.values()), "invalid yield")


def _panel(panel, city, center, public=False):
    d._fields(panel, "city pos total model ledger adjustment")
    require(same([panel["city"], panel["pos"]], [city, center]), "different founding site")
    for name in ("total", "model"):
        _yields(panel[name])
    change = panel["adjustment"]
    if public:
        _yields(change)
    else:
        require(change is None, "inherited correction")
    for k, value in panel["total"].items():
        require(isclose(value, panel["model"][k] + (change[k] if public else 0), abs_tol=1e-9),
                "yield does not include the recorded correction")
    ledger = panel["ledger"]
    d._fields(ledger, "center tiles tile_adjustments specialists districts")
    _yields(ledger["center"])
    require(not ledger["specialists"] and not ledger["districts"] and not ledger["tile_adjustments"],
            "unexpected founding modifiers")
    positions = {_pos(center)}
    for tile, yields in ledger["tiles"]:
        pos = _pos(tile)
        require(pos not in positions, "duplicate worked tile")
        positions.add(pos)
        _yields(yields)


def _score(case, *, site=None):
    d._fields(case, "projected baseline cleared candidates")
    projected, baseline, cleared = case["projected"], case["baseline"], case["cleared"]
    city, center = baseline["native"]["city"], baseline["native"]["pos"]
    require(site is None or same([city, center], list(site)), "panel does not match archived city")
    require(uint(city) and uint(projected["city"]) and projected["city"] >= 1048576,
            "invalid projected city identity")
    _panel(projected, projected["city"], center)

    def compare(pair):
        d._fields(pair, "native public")
        _panel(pair["native"], city, center)
        _panel(pair["public"], city, center, public=True)
        require(all(isclose(value, pair["public"]["total"][k], abs_tol=1e-9)
                    for k, value in pair["native"]["total"].items()), "public panel does not reconcile")
        return (pair["native"]["total"]["production"], pair["public"]["adjustment"]["production"])

    native, correction = compare(baseline)
    stripped, remaining = compare(cleared)
    candidates = case["candidates"]
    require(type(candidates) is list and (candidates or same(cleared, baseline)), "invalid empty intervention")
    seen, isolated, resources = set(), [], []
    for candidate in candidates:
        d._fields(candidate, "pos resource tile bare_tile alone without")
        pos = _pos(candidate["pos"])
        require(pos not in seen and type(candidate["resource"]) is str and candidate["resource"],
                "ambiguous candidate identity")
        seen.add(pos)
        for k in ("tile", "bare_tile"):
            _yields(candidate[k])
        alone = compare(candidate["alone"])
        without = compare(candidate["without"])
        require(len(candidates) != 1 or (same(candidate["alone"], baseline) and same(candidate["without"], cleared)),
                "single resource restoration failed to reproduce paired inputs")
        if alone == (native, correction) and without == (stripped, remaining) and native != stripped:
            isolated.append(list(pos))
        resources.append(dict(pos=list(pos), name=candidate["resource"],
                              production=candidate["tile"]["production"],
                              bare=candidate["bare_tile"]["production"],
                              alone=alone[0], without=without[0], alone_correction=alone[1],
                              without_correction=without[1]))
    model, observed = (baseline["public"][field]["production"] for field in ("model", "total"))
    expected = projected["total"]["production"]
    return dict(city=city, center=center, projected=expected, model=model, native=native, observed=observed,
                correction=correction, cleared=stripped, remaining=remaining, isolated=isolated,
                resources=resources, native_ledger=baseline["native"]["ledger"],
                public_ledger=baseline["public"]["ledger"], cleared_ledger=cleared["native"]["ledger"],
                forecast=(expected, model, native, observed, correction, stripped, remaining) ==
                         (5, 5, 6, 6, 1, 5, 0) and len(isolated) == 1)


def _paths():
    raw = gzip.decompress(HISTORY.read_bytes())
    require(sha256(raw).hexdigest() == COMMITMENT, "changed historical openings")
    for line in raw.splitlines():
        record = decode(line)
        if record["row"]["variant"] != "M-V-0-checkpoint":
            continue
        key = record["row"]["key"]
        prefix = []
        for event in record["events"]:
            if event["arm"] == "N" or event["index"] is None:
                continue
            prefix.append({k: event[k] for k in ("turn", "action", "index", "prefix_len", "source", "before", "after")})
            offered, = [x["before"] for x in event["resources"] if x["field"] == "offered_prefix"]
            prefix[-1]["menu"] = offered
            if event["action"]["type"] == "found_city":
                break
        require(prefix and prefix[-1]["action"]["type"] == "found_city", "no matched founding")
        settler, = [e["before"] for e in event["units"]
                    if e["field"] == str(event["action"]["unit"]) and e["after"] is None]
        founded, = event["captures"]
        require(settler["type"] == "settler" and settler["owner"] == key["seat"]
                and same(founded["after"], [key["seat"], None]) and founded["before"] is None
                and same(event["queues"], [dict(field=founded["field"], before=None, after=[])]),
                "missing historical founding evidence")
        yield (key["seed"], key["seat"]), prefix, (int(founded["field"]), settler["pos"])


def _match(live, archived):
    adjusted = []
    for attempt in live:
        d._fields(attempt, "turn action index prefix_len source menu before after at_three")
        step = dict(attempt)
        comparison = step.pop("at_three")
        require(uint(step["index"]) and step["index"] < len(step["menu"]) == step["prefix_len"]
                and same(step["menu"][step["index"]], step["action"]), "wrong indexed choice")
        for key, stamp in zip(("before", "after"), comparison, strict=True):
            require(turn_receipts._stamp(step[key]) and turn_receipts._stamp(stamp)
                    and step[key]["log"] == stamp["log"] and step[key]["game"] != stamp["game"]
                    and step[key]["visible"] != stamp["visible"], "invalid limit comparison")
            step[key] = stamp
        adjusted.append(step)
    return same(adjusted, archived)


def verify(text):
    try:
        require(extract(text) == text, "unrelated founding material")
        rows = []
        for line, (key, path, site), expected in zip(text.splitlines(), _paths(), d.KEYS, strict=True):
            case = decode(line[len(TAG):])
            d._fields(case, "seed seat evidence")
            evidence = case["evidence"]
            d._fields(evidence, "path panels closing rollbacks commits")
            require(key == expected and same([case["seed"], case["seat"]], list(key))
                    and evidence["path"][-1]["action"]["type"] == "found_city", "different assignment")
            live = evidence["path"]
            matched = _match(live, path)
            close = evidence["closing"]
            require(type(close) is list and close and all(e["plan"] == 1 for e in close)
                    and same([evidence["rollbacks"], evidence["commits"]], [1, 0])
                    and any(same(e["action"], live[-1]["action"]) for e in close),
                    "wrong founding proposal or checkpoint disposition")
            row = _score(evidence["panels"], site=site if matched else None)
            row["matched"] = matched
            row["forecast"] &= matched
            if key[0] != 100139:
                row["forecast"] = None
            rows.append(dict(seed=key[0], seat=key[1], turn=live[-1]["turn"], indices=[e["index"] for e in live],
                             closing=close[-1]["status"], **row))
        return dict(scope="engineering", promotion="HOLD", archive_sha256=COMMITMENT, rows=rows,
                    forecast=all(r["forecast"] for r in rows if r["seed"] == 100139))
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError(f"malformed founding comparison ({exc})") from exc
