"""Compare already classified public proposals with the two frozen Accord tables."""
import csv
from hashlib import sha256
from pathlib import Path


_ACCORD = Path(__file__).resolve().parents[1] / "accord-7cca004"
_SHA256 = {
    "peace_age.csv": "8ce6aa1c3d36b81d89dbb9ea708e92231f73df80da15f70c6545157b266386fd",
    "trials.csv": "375b70a6acb12d7ce864c5e151265ce8df46868f135d3dee74e78dec09fe38b2",
}
_FIELDS = set("seed seat branch turn earliest latest age_min age_max status corroborated first_seen".split())
_STATUSES = ("young", "elapsed", "unknown", "peace")
_MINIMUM = 8


def _table(name):
    data = (_ACCORD / name).read_bytes()
    if sha256(data).hexdigest() != _SHA256[name]:
        raise ValueError(f"{name} SHA-256 mismatch")
    return csv.DictReader(data.decode("utf-8").splitlines())


def _key(row):
    return int(row["seed"]), int(row["seat"]), row["branch"], int(row["turn"])


def _status(age_min, age_max):
    if age_max < _MINIMUM:
        return "young"
    return "elapsed" if age_min >= _MINIMUM else "unknown"


def _index(rows):
    if type(rows) is not list or len(rows) != 56:
        raise ValueError("expected 56 classified proposals")
    indexed = {}
    for r in rows:
        if (type(r) is not dict or r.keys() != _FIELDS or type(r["branch"]) is not str
                or any(type(r[k]) is not int for k in ("seed", "seat", "turn"))
                or type(r["corroborated"]) is not bool or r["status"] not in _STATUSES):
            raise ValueError("invalid classified proposal")
        turn, seen = r["turn"], r["first_seen"]
        if seen is not None and (type(seen) is not int or not 1 <= seen <= turn):
            raise ValueError("invalid first wartime observation")
        lo, hi, age_min, age_max = (r[k] for k in ("earliest", "latest", "age_min", "age_max"))
        if lo is None:
            if ((hi, age_min, age_max) != (None, None, None)
                    or r["corroborated"] or r["status"] not in ("unknown", "peace")):
                raise ValueError("invalid unbounded classification")
        elif (any(type(n) is not int for n in (lo, hi, age_min, age_max)) or not 1 <= lo <= hi <= turn
              or hi - lo > 1 or (age_min, age_max) != (turn - hi, turn - lo)
              or r["corroborated"] != (lo == hi)
              or r["status"] != _status(age_min, age_max)):
            raise ValueError("inconsistent public bounds")
        indexed[_key(r)] = r
    return indexed


def _trials():
    trials = {}
    for t in _table("trials.csv"):
        d = trials.setdefault(_key(t), dict(refused=[], queued=[], no_attempt=0))
        # These columns count immediate effects, excluding prevented repeats.
        if t["refused_peace"] == "1":
            d["refused"].append([int(t["mask"]), t["variant"]])
        elif t["pending"] == "1":
            d["queued"].append([int(t["mask"]), t["variant"]])
        else:
            d["no_attempt"] += 1
    return trials


def _date(lo, hi, declared):
    if lo is None:
        return "unknown"
    if not lo <= declared <= hi:
        return "outside"
    return "exact" if lo == hi else "interval"


def _score(panel, status, date):
    dates = dict(exact=0, interval=0, outside=0, unknown=0)
    statuses, refused, queued = (dict.fromkeys(_STATUSES, 0) for _ in range(3))
    agreed = 0
    for r in panel:
        dates[r[date]] += 1
        s = r[status]
        statuses[s] += 1
        agreed += s == r["prior_status"]
        refused[s] += len(r.get("refused", ()))
        queued[s] += len(r.get("queued", ()))
    unknown = statuses["unknown"]
    met = refused["young"] == sum(refused.values()) and queued["elapsed"] == sum(queued.values())
    return dict(dates=dates, statuses=statuses, agreed=agreed, unknown=unknown,
                counterexamples=len(panel) - agreed - unknown, refused=refused, queued=queued,
                forecast_met=met)


def compare(rows):
    """Score only after independent verification and public classification.

    public and first_seen count date coverage and age agreement per proposal,
    then status per actual refused or queued submission. Each forecast needs
    every submission on the predicted side of the minimum. decisions retains
    [mask, variant] repetitions and nonattempt counts for each selected turn.
    unselected_exceptions explains uncertain or conflicting public dates and
    either rule's age misses outside those decisions.
    """
    indexed = _index(rows)
    prior = {_key(p): p for p in _table("peace_age.csv")}
    if indexed.keys() != prior.keys():
        raise ValueError("expected each Accord proposal exactly once")
    trials = _trials()
    if trials.keys() != {k for k, p in prior.items() if p["selected"] == "True"}:
        raise ValueError("unmatched Accord trials")

    panel, decisions, exceptions = [], [], []
    for key, p in prior.items():
        r = indexed[key]
        declared, seen = int(p["declared"]), r["first_seen"]
        age = None if seen is None else r["turn"] - seen
        prior_status = "young" if p["too_early"] == "True" else "elapsed"
        naive = "unknown" if age is None else _status(age, age)
        entry = dict(r, declared=declared, war_age=int(p["war_age"]), prior_status=prior_status,
                     date_match=_date(r["earliest"], r["latest"], declared),
                     first_seen_date_match=_date(seen, seen, declared), first_seen_age=age,
                     first_seen_status=naive, **trials.get(key, {}))
        panel.append(entry)
        if key in trials:
            decisions.append(entry)
        elif entry["date_match"] != "exact" or r["status"] != prior_status or naive != prior_status:
            exceptions.append(entry)

    histories = len({key[:3] for key in prior})
    attempted = sum(bool(d["refused"] or d["queued"]) for d in decisions)
    refused = sum(len(d["refused"]) for d in decisions)
    queued = sum(len(d["queued"]) for d in decisions)
    skipped = sum(d["no_attempt"] for d in decisions)
    return dict(disposition="HOLD", minimum=_MINIMUM,
                interpretation="Age is a necessary condition only. A queued offer does not establish acceptance.",
                assignments=8, terrain_excluded=8 - histories, histories=histories, proposals=len(panel),
                unselected=len(panel) - len(decisions), selected=len(decisions), attempted_decisions=attempted,
                refused_decisions=sum(bool(d["refused"]) for d in decisions),
                queued_decisions=sum(bool(d["queued"]) for d in decisions),
                no_attempt_decisions=len(decisions) - attempted, trials=skipped + refused + queued,
                no_attempt_trials=skipped, submissions=refused + queued, refused=refused, queued=queued,
                public=_score(panel, "status", "date_match"),
                first_seen=_score(panel, "first_seen_status", "first_seen_date_match"),
                decisions=decisions, unselected_exceptions=exceptions)
