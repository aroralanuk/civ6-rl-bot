"""Cross-check the proposed Task 29 comparisons without allocating a roster."""
import csv
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parents[1]
sys.path.insert(0, str(RESULTS.parents[1]))
from scripts.av2 import causes as c, interventions as iv
from scripts.av2.causes import require, same

REVISION = "1963cd9e8a0f885110e8da54c48b98d382faeb1c"


def _design(d):
    plan = iv.contrast_plan()
    source = d["source"]
    require(d["status"] == "draft" and d["authorized"] is False and d["promotion"] == "HOLD"
            and source["revision"] == REVISION, "changed draft status")
    require(source["template"] == "tools/ttm/tests/fixtures/av2_screen1.json"
            and same(plan, c.read(c.ROOT / source["template"]))
            and all(same(source[k], plan[k]) for k in ("schema", "inventory_sha256", "design_sha256"))
            and all(same(d[k], plan[k]) for k in ("study", "maps", "seats", "civvis", "fog_honest", "panels")),
            "draft and registered controls disagree")
    groups = d["registered"]
    require({k:len(v) for k,v in groups.items()} == {"U": 20, "F": 18, "M": 18}, "profile sizes")
    variants = {name: arms[profile] | patch for profile, arms in groups.items()
                for name, patch in arms.items()}
    require(len(variants) == 56 and same(variants, plan["variants"]), "treatment mismatch")
    count = d["registered_edges"]["count"]
    require(count == len(plan["edges"]) == 69, "edge count")
    for e in plan["edges"]:
        left, right = (variants[e[k]] for k in ("control", "variant"))
        require({k for k in left.keys() | right.keys() if not same(left.get(k), right.get(k))}
                == {e["factor"]}, "nonisolated registered contrast")

    usage = d["planned_cost"]
    base, pairs = plan["pairs_per_variant"], plan["outcomes"]
    expected = dict(workers=1, variants=len(variants), pairs_per_variant=base,
                    independent_N_starts=base, pairs=pairs, paired_starts=2*pairs,
                    total_starts=base+2*pairs)
    require(all(same(usage[k], v) for k, v in expected.items()), "physical start accounting")
    registered = d["registered_interaction"]
    require(registered["factors"] == ["exact_membership", "queue_rules"]
            and registered["cells"] == {"00":"U", "01":"U-queue", "10":"U-site", "11":"U-exact-queue"},
            "wrong production interaction")
    splits = [("government", "cards", "G"), ("unit-building", "district", "P")]
    require(len(d["provisional_2x2"]) == len(splits), "provisional comparisons")
    for spec, (first, second, whole) in zip(d["provisional_2x2"], splits, strict=True):
        cells = spec["cells"]
        require(cells == {"00":"U", "10":"U-without-"+first, "01":"U-without-"+second,
                          "11":"U-without-"+whole}, "provisional corners")
        a, b, union = (set(variants[cells[k]]["skip"]) for k in ("10", "01", "11"))
        require(a and b and a.isdisjoint(b) and a | b == union, "deletions do not partition group")
    return dict(variants=len(variants), edges=count, provisional=len(splits), planned_starts=base+2*pairs)


def _witnesses(index):
    require(index["schema"] == "av2.task29.witnesses/1" and index["phase"] == "pre-data draft"
            and index["frozen"] is False and index["evidence_commit"] == REVISION
            and index["promotion"] == index["screening"] == "HOLD", "changed witness scope")
    rows = index["witnesses"]
    require(len(rows) == len({row["id"] for row in rows}) == 22
            and {r["group"] for r in rows} == set("G P G/P Q Mv Gv T Bp Fm Dp O executor vision".split()),
            "incomplete witness set")
    paths = set()
    for row in rows:
        require(all(isinstance(row[k], str) and row[k].strip() for k in
                    ("id", "affected", "first_break", "support", "counterevidence",
                     "competing_explanation", "next_test")), "empty witness entry")
        require(isinstance(row["sources"], list) and row["sources"], "unsourced claim")
        for path in row["sources"]:
            src = (RESULTS / path).resolve()
            require(src.is_relative_to(RESULTS) and src.is_file() and src.parent.parent == RESULTS
                    and src.parent != HERE.parent, "missing or ineligible witness source")
            paths.add(src)

    # These are observed request denominators, separate from the proposed comparisons.
    inventory = "families-992b59c6b868/coverage.csv"
    with (RESULTS / inventory).open(newline="", encoding="utf-8") as f:
        families = {r["tag"]:r for r in csv.DictReader(f)}
    references = dict(Gv="appoint_governor", T="trade_route", Bp="buy_plot",
                      Fm="link_units", Dp="accept_deal", O="congress_vote")
    for group, tag in references.items():
        row, = (w for w in rows if w["group"] == group)
        counts = families[tag]
        require(inventory in row["sources"] and counts["group"] == group
                and row["affected"].startswith(counts["M_cases"] + "/100 ")
                and f'{int(counts["U_requests"]):,}' in row["support"]
                and f'{int(counts["M_requests"]):,}' in (row["first_break"] + " " + row["support"]),
                "family counts disagree for " + group)
    return dict(witnesses=len(rows), sources=len(paths), family_counts=len(references))


def validate(designs, witnesses):
    return _design(designs) | _witnesses(witnesses) | dict(authorized=False, promotion="HOLD")


if __name__ == "__main__":
    print(json.dumps(validate(c.read(HERE/"designs.json"), c.read(HERE/"witnesses.json")), sort_keys=True))
