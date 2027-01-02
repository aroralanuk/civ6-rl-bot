"""Descriptive Task 29 contrasts on already verified local deployment receipts."""
from collections.abc import Iterable
from itertools import product
import re

from . import interventions
from .causes import require


PREFIXES = tuple(product(interventions.SEEDS, (0, 1), ("blocked", "open")))
SETTINGS = tuple(f"{i:03b}" for i in range(8))
MARKERS = ("seed", "seat", "branch", "bits")
FLAGS = ("purchased", "arrived", "binding_attempted", "replanned")
MEASURES = (*FLAGS, "decisions")
FIELDS = {*MARKERS, "origin", "eligible", "reason", *MEASURES}


def _validate(row, key, bits):
    require(type(row) is dict and row.keys() == FIELDS, "invalid deployment fields")
    require(all(type(row[k]) is type(v) and row[k] == v
                for k, v in zip(MARKERS, (*key, bits), strict=True)),
            f"expected deployment assignment {key} {bits}")
    require(type(row["origin"]) is str and re.fullmatch("[0-9a-f]{64}", row["origin"]),
            "invalid deployment origin")
    require(type(row["eligible"]) is bool, "invalid eligibility")
    if row["eligible"]:
        require(row["reason"] is None and all(type(row[k]) is bool for k in FLAGS)
                and type(row["decisions"]) is int, "invalid deployment observation")
    else:
        require(type(row["reason"]) is str and row["reason"] == "terrain"
                and all(row[k] is None for k in MEASURES), "invalid terrain exclusion")


def _switches(observations):
    # The buy precedes execution and retry. A retry can recover a failed move
    # or propose EndTurn without a birth. Only buy and deploy consume indices.
    restored_buy = observations["100"]["purchased"]
    for bits, obs in observations.items():
        offer, binding, retry = bits
        bought, arrived = obs["purchased"], obs["arrived"]
        require(bought == (offer == "1" and restored_buy), "purchase changed outside offer")
        require((not arrived or bought) and obs["decisions"] == bought + arrived,
                "inconsistent deployment or decision count")
        require(obs["binding_attempted"] == (binding == "1" and bought), "invalid binding trigger")
        # Use the no-retry twin, even when the fresh proposal led to arrival.
        failed = not observations[bits[:2] + "0"]["arrived"]
        require(obs["replanned"] == (retry == "1" and failed) and (failed or arrived),
                "invalid retry trigger or changed completed plan")
        obs.update(binding_available=bought, replan_available=failed)


def summarize(rows):
    """Keep the fixed assignment order for every all-off difference vector.

    The caller verifies the raw evidence, including terrain and proposal history.
    Each extra plan costs one even if it submits no action.
    """
    require(isinstance(rows, Iterable), "expected ordered deployment rows")
    origins, eligibility, prefixes = {}, {}, {}
    cells = {bits: dict.fromkeys(("assigned", "eligible", *MEASURES), 0) for bits in SETTINGS}
    for (key, bits), row in zip(product(PREFIXES, SETTINGS), rows, strict=True):
        _validate(row, key, bits)
        require(origins.setdefault(key, row["origin"]) == row["origin"], "changed prefix origin")
        require(eligibility.setdefault(key[:2], row["eligible"]) == row["eligible"],
                "terrain eligibility changed across settings or branches")
        if bits == "000":
            prefixes[key] = dict(seed=key[0], seat=key[1], branch=key[2], origin=row["origin"],
                                 eligible=row["eligible"], reason=row["reason"], observations={})
        obs = {k: row[k] for k in MEASURES}
        prefixes[key]["observations"][bits] = obs
        cell = cells[bits]
        cell["assigned"] += 1
        if row["eligible"]:
            cell["eligible"] += 1
            for k in MEASURES:
                cell[k] += obs[k]
        else:
            obs.update(binding_available=None, replan_available=None)

    for prefix in prefixes.values():
        if prefix["eligible"]:
            _switches(prefix["observations"])
    effects = {}
    for field in ("purchased", "arrived", "replanned"):
        label = "replan_cost" if field == "replanned" else field
        values = ((key, p["origin"], tuple(map(int, bits)), int(obs[field]) if p["eligible"] else None)
                  for key, p in prefixes.items() for bits, obs in p["observations"].items())
        for mask, vector in interventions.effects(origins, values).items():
            effects.setdefault(mask, {})[label] = vector
    return dict(scope="engineering", promotion="HOLD", factors=["offer", "binding", "replan"],
                prefixes=list(prefixes.values()), cells=cells, effects=effects)
