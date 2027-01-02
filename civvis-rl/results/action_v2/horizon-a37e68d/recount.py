"""Independently recount the four caller-authenticated three-turn openings."""

import gzip
from hashlib import sha256
import json
import math
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[3]
KEYS = ((100123, 0), (100123, 1), (100139, 0), (100139, 1))
TAG = "av2_horizon case "
STEP = "turn action index prefix_len source before after"
YIELDS = "food production culture gold science faith"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def fields(obj, names):
    require(type(obj) is dict and obj.keys() == set(names.split()), f"expected fields {names}")


def uint(value):
    return type(value) is int and value >= 0


def same(a, b):
    # Preserve the distinction between integer IDs, floats and booleans.
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(b, sort_keys=True, allow_nan=False)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def finite(token):
    value = float(token)
    require(math.isfinite(value), "non-finite number")
    return value


def authenticated(path, packed_digest, raw_digest):
    packed = path.read_bytes()
    require(sha256(packed).hexdigest() == packed_digest, f"{path.name} archive SHA-256 mismatch")
    raw = gzip.decompress(packed)
    require(sha256(raw).hexdigest() == raw_digest, f"{path.name} content SHA-256 mismatch")
    return raw.splitlines()


def openings(lines):
    """Recover the indexed V0 prefix and the actual city created by the Settler."""
    for line in lines:
        record = json.loads(line)
        if record["row"]["variant"] != "M-V-0-checkpoint":
            continue
        key = record["row"]["key"]
        seat = key["seat"]
        path = []
        for event in record["events"]:
            if event["arm"] != "V" or event["index"] is None:
                continue
            menu, = (r["before"] for r in event["resources"] if r["field"] == "offered_prefix")
            path.append(dict(menu=menu, **{k: event[k] for k in STEP.split()}))
            if event["action"]["type"] == "found_city":
                break
        else:
            raise ValueError("missing historical founding")
        unit = event["action"]["unit"]
        settler, = (u["before"] for u in event["units"] if u["field"] == str(unit) and u["after"] is None)
        city, = event["captures"]
        require(key["max_turns"] == 3 and event["status"] == "applied" and settler["type"] == "settler"
                and settler["id"] == unit and settler["owner"] == seat
                and city["before"] is None and city["after"] == [seat, None]
                and event["queues"] == [dict(field=city["field"], before=None, after=[])],
                "unproven historical founding")
        yield (key["seed"], seat), path, (int(city["field"]), settler["pos"])


def controls():
    # Pin both tracked archives and the public, uncompressed commitments from
    # scripts/av2/founding.py and retry-da0c0c9/verify.py before JSON decoding.
    history = authenticated(
        ROOT / "tests/fixtures/av2_founding_m.jsonl.gz",
        "d0d26ff15929d3867fc7d6ba31e81c851d136da7fdad5d5427d6c5c6ad499f64",
        "75117ee4912b25e3fd5d9539d7551a2a7b88c1e88d769a320612a03222ecbbd7")
    retry = authenticated(
        ROOT / "results/action_v2/retry-da0c0c9/founding.txt.gz",
        "dd769f39afd4feaaebd571c876fb3dd66d806cda667a72da1fd2756394cd7b95",
        "2ba0619fb1ef66f1bb32d2eb98a1ecc268ade7c06e95fa30a22a0638fee96b7e")
    for key, (original, path, site), line in zip(KEYS, openings(history), retry, strict=True):
        prior = json.loads(line.removeprefix(b"av2_founding case "))
        require(key == original == (prior["seed"], prior["seat"]), "wrong control order")
        yield key, path, site, prior["evidence"]["panels"]


def action(order):
    require(type(order) is dict and type(order["type"]) is str and order["type"].strip(), "invalid order")
    if order["type"] in ("move", "move_to", "fortify", "found_city"):
        require(uint(order["unit"]), "invalid unit ID")
    if order["type"] in ("move", "move_to"):
        position(order["to"])
    if order["type"] == "found_city":
        fields(order, "type unit")


def check_path(path):
    require(type(path) is list and path, "empty path")
    for number, step in enumerate(path, start=1):
        fields(step, STEP + " menu")
        menu, index = step["menu"], step["index"]
        require(uint(step["turn"]) and 1 <= step["turn"] <= 3
                and step["source"] in ("learner_attempt", "fallback"), "invalid turn or source")
        require(type(menu) is list and uint(index) and uint(step["prefix_len"])
                and index < len(menu) == step["prefix_len"] and same(menu[index], step["action"]),
                "invalid indexed action")
        for order in menu:
            action(order)
        require((step["action"]["type"] == "found_city") == (number == len(path)),
                "path must end at first founding")
        for stamp in (step["before"], step["after"]):
            fields(stamp, "game visible log")
            require(all(re.fullmatch("fnv1a64:[0-9a-f]{16}", stamp[k]) for k in ("game", "log"))
                    and re.fullmatch("[0-9a-f]{64}", stamp["visible"]), "invalid stamp")


def closing(evidence):
    entries = evidence["closing"]
    require(type(entries) is list and entries
            and same([evidence["rollbacks"], evidence["commits"]], [1, 0]), "expected one rollback")
    for i, entry in enumerate(entries):
        fields(entry, "plan offset action status")
        action(entry["action"])
        require(same([entry["plan"], entry["offset"]], [1, i])
                and type(entry["status"]) is str and entry["status"].strip(), "invalid closing disposition")
    require(any(same(e["action"], evidence["path"][-1]["action"]) for e in entries),
            "missing founding proposal")
    return entries[-1]["status"]


def position(pos):
    require(type(pos) is list and len(pos) == 2 and all(map(uint, pos)), "invalid position")
    return tuple(pos)


def yields(row):
    fields(row, YIELDS)
    require(all(type(v) in (float, int) and math.isfinite(v) for v in row.values()), "invalid yields")


def panel(record, city, center, *, public=False):
    fields(record, "city pos total model ledger adjustment")
    require(same([record["city"], record["pos"]], [city, center]), "different founding site")
    yields(record["total"])
    yields(record["model"])
    adjustment = record["adjustment"]
    if public:
        yields(adjustment)
    else:
        require(adjustment is None, "unexpected correction")
    for kind, total in record["total"].items():
        corrected = record["model"][kind] + (adjustment[kind] if public else 0)
        require(math.isclose(total, corrected, abs_tol=1e-9), "inconsistent model and correction")

    ledger = record["ledger"]
    fields(ledger, "center tiles tile_adjustments specialists districts")
    yields(ledger["center"])
    modifiers = ("tile_adjustments", "specialists", "districts")
    require(type(ledger["tiles"]) is list and all(ledger[k] == [] for k in modifiers), "invalid founding ledger")
    worked = {position(center)}
    for tile, amounts in ledger["tiles"]:
        coord = position(tile)
        require(coord not in worked, "duplicate worked tile")
        worked.add(coord)
        yields(amounts)


def production(pair, site):
    fields(pair, "native public")
    native, public = pair["native"], pair["public"]
    panel(native, *site)
    panel(public, *site, public=True)
    require(all(math.isclose(public["total"][k], v, abs_tol=1e-9) for k, v in native["total"].items()),
            "native and observed totals differ")
    return native["total"]["production"], public["adjustment"]["production"]


def measure(panels, archived_site):
    fields(panels, "baseline projected cleared candidates")
    baseline, cleared = panels["baseline"], panels["cleared"]
    actual = baseline["native"]
    site = actual["city"], actual["pos"]
    require(uint(site[0]) and (archived_site is None or same(site, archived_site)),
            "wrong historical city or center")
    projected = panels["projected"]
    handle = projected["city"]
    require(uint(handle) and handle >= 1048576, "invalid projected city")
    panel(projected, handle, site[1])
    original = production(baseline, site)
    stripped = production(cleared, site)
    candidates = panels["candidates"]
    require(type(candidates) is list and (candidates or same(baseline, cleared)), "unexplained removal")
    seen, isolated = set(), []
    for candidate in candidates:
        fields(candidate, "pos resource tile bare_tile alone without")
        pos = position(candidate["pos"])
        require(pos not in seen and type(candidate["resource"]) is str and candidate["resource"].strip(),
                "duplicate or unidentified resource")
        seen.add(pos)
        yields(candidate["tile"])
        yields(candidate["bare_tile"])
        alone = production(candidate["alone"], site)
        without = production(candidate["without"], site)
        if len(candidates) == 1:
            require(same(candidate["alone"], baseline) and same(candidate["without"], cleared),
                    "single resource interventions disagree")
        if original[0] != stripped[0] and alone == original and without == stripped:
            isolated.append(list(pos))
    return dict(native=original[0], model=baseline["public"]["model"]["production"],
                projected=projected["total"]["production"], correction=original[1],
                cleared=stripped[0], remaining=stripped[1], isolated=isolated)


def recount(text: str) -> list[dict]:
    """Compare literal stamps to the original openings and full panels to the later retry."""
    require(type(text) is str and text.endswith("\n"), "expected newline-terminated cases")
    lines = text[:-1].split("\n")
    require(len(lines) == len(KEYS), "expected four cases")
    rows = []
    for line, (key, original, site, prior) in zip(lines, controls(), strict=True):
        try:
            require(line.startswith(TAG + "{") and line.endswith("}"), "invalid horizon framing")
            case = json.loads(line[len(TAG):], object_pairs_hook=unique, parse_float=finite, parse_constant=finite)
            fields(case, "seed seat max_turns evidence wrap")
            require(same([case["seed"], case["seat"], case["max_turns"]], [*key, 3]), "wrong assignment")
            evidence = case["evidence"]
            fields(evidence, "path panels closing rollbacks commits")
            path, panels = evidence["path"], evidence["panels"]
            check_path(path)
            matched = same(path, original)
            effects = measure(panels, site if matched else None)
            rows.append(dict(seed=key[0], seat=key[1], matched=matched, same_panels=same(panels, prior),
                             **effects, closing=closing(evidence)))
        except (KeyError, TypeError, ValueError, IndexError, OverflowError) as exc:
            raise ValueError(f"invalid horizon case {key} ({exc})") from exc
    return rows
