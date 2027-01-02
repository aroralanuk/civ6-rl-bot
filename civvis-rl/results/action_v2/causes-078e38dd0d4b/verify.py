"""Reproduce the closed C study from its original serial receipts. No simulator calls."""
import argparse
from collections import Counter, defaultdict
import csv
import io
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from scripts.av2 import causes as c, faith, trajectories
from scripts.av2.causes import fields, require

RUN = "078e38dd0d4b7e6f75cf9895aefc80d150e035016bff340d072428ddcb152092"
ARCHIVE = "25df87924de83b9742dac72d8c97734b50a4f3dd763b27803e89e6a319e4a249"
BASELINE = "2e0f66d00ae472e66d3eb0db0d9c699e7326069444ec0b88a9c1b7826f81b86b"
LEDGER = "47e532e4e54e4eb11579bf279174014f92ecc2c57134ca6c83275c54c4f8a88a"


def inventory(root):
    manifest = root / "SHA256SUMS"
    require(c.sha(manifest) == ARCHIVE, "archive inventory changed")
    files = sorted((p for p in root.rglob("*") if p.is_file() and p != manifest), key=str)
    require(len(files) == 419 and not any(p.is_symlink() for p in root.rglob("*")), "archive shape")
    for p, line in zip(files, manifest.read_text().splitlines(), strict=True):
        require(line == f"{c.sha(p)}  {p.relative_to(root).as_posix()}", f"archive mismatch {p}")


def csv_bytes(rows):
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue().encode()


def pretty(value):
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def identity(row):
    seed, seat, mode = c.case(row["key"])
    return dict(seed=seed, seat=seat, mode=mode)


def requests(events):
    """Retain the first broken dependency for each producer, including joint causes."""
    req, invalid, actions = {}, {}, {}
    for e in events:
        if e["status"] != "request":
            continue
        r = fields(e)["request"][1]
        step, flags = r["step"], set(r["flags"])
        req[step] = e, r
        actions[step] = e["action"]
        for source in [*r["links"].values(), *r["ancestors"]]:
            if source and "action" in source:
                actions[source["step"]] = source["action"]
        difference = not r["legacy_covered"] or bool(flags & {"expansion", "partial", "id_collision"})
        if c.invalidated_consumer(flags, r["reconstructed"], difference):
            for source in r["links"].values():
                if source is not None:
                    invalid.setdefault(source["step"], (step, r["kind"]))
    return req, invalid, actions


def melee(row, req, invalid, actions):
    attacks = [(e, r, fields(e, "units")) for e, r in req.values() if r["kind"] == "attack"]
    for e, r, units in attacks:
        actor = units["actor"][0]
        flags = set(r["flags"])
        reason = c.historical_melee_miss(e, r, flags, actor)
        if reason is None:
            continue
        projected, actual = units["birth"]
        source = units["birth_source"][0] or {}
        step = source.get("step")
        origin = source.get("kind", source.get("source", "initial"))
        consumer, kind = invalid.get(step, (None, None))
        purchase = source.get("action", {}) if origin == "buy" else {}
        inputs = source.get("inputs", {})
        govt = actions.get(inputs.get("government"), {}).get("government")
        target = fields(e, "captures")["target"][0]
        real, view = (fields(e)["clone_apply"][1][side]["error"] for side in ("real", "view"))
        require("post_treatment" in flags and "prior_divergence" in flags and e["index"] is None
                and "loss" not in r["links"] and real is not None,
                "miss before prior divergence or attempted miss")
        # A later order may name the same birth under a different numeric ID.
        # This is corroboration after divergence, never retroactive coverage.
        later = [(other["action"]["unit"], data["step"]) for other, data, u in attacks
                 if projected and data["step"] > r["step"] and data["legacy_covered"]
                 and u["birth"][1] == projected and other["action"]["target"] == e["action"]["target"]
                 and other["action"]["unit"] != e["action"]["unit"]]
        debit = probe = None
        if purchase:
            debit = source["projected_debit"][purchase["currency"]]
            require(source["known"] and not source["executed"] and debit > 0
                    and not any(source["actual_debit"].values()) and r["links"]["birth"] == source
                    and projected["owner"] == e["seat"] and projected["kind"] == purchase["unit"]
                    and projected["step"] == step == e["parent"] < consumer <= r["step"]
                    and source["turn"] == e["turn"], "detached purchase or invalid consumer")
            if step in req:
                probe = fields(req[step][0])["clone_apply"][1]["real"]["error"] or "accepted"
        yield dict(**identity(row), turn=e["turn"], offset=e["order_offset"], step=r["step"],
                   unit_id=e["action"]["unit"], target_q=e["action"]["target"][0],
                   target_r=e["action"]["target"][1], visible=int(target["visible"]),
                   occupants=len(target["units"]), city_target=int(target["city"] is not None),
                   historical=reason, primary=r["primary"], real_error=real, view_error=view,
                   origin=origin, producer=step, producer_offset=source.get("offset"),
                   producer_status=source.get("primary"), producer_executed=source.get("executed"),
                   planned_unit=(projected or {}).get("kind"), planned_owner=(projected or {}).get("owner"),
                   observed_unit=(actual or {}).get("kind"), observed_owner=(actor or {}).get("owner"),
                   currency=purchase.get("currency"), city=purchase.get("city"),
                   projected_debit=debit, actual_debit=int(source["actual_debit"][purchase["currency"]])
                   if purchase else None, purchase_probe=probe,
                   prerequisites=" ".join(sorted(inputs)), government=govt, root=r["root"].get("kind"),
                   first_invalidated_step=consumer, first_invalidated_kind=kind,
                   later_actor=later[0][0] if later else None, later_step=later[0][1] if later else None)


def intervention(row, chain, req):
    comparison = chain["comparison"]
    cf, = [e for e in chain["events"] if e["status"] == "counterfactual"]
    data = fields(cf)
    first, first_request = req[comparison["first"]]
    effect, _ = req[comparison["consequential"]]
    witness = fields(effect)
    a, b = witness["reachable"]
    require(effect["action"] == {"type": "government", "government": "chiefdom"}
            and 4 <= effect["turn"] <= 7
            and [i["government"] for i in witness["projected_effect"]] == [None, "chiefdom"]
            and [i["government"] for i in witness["actual_effect"]] == [None, None]
            and (a["prefix"], a["count"]) == (b["prefix"], b["count"])
            and a["orders_left"] + 1 == b["orders_left"], "first measurable effect changed")
    if comparison["gate"] == "move_to_endpoint":
        unit = fields(first, "units")["actor"][0]
        action = cf["action"]
        q, r = unit["pos"]
        x, y = action["to"]
        require(unit["type"] == "settler" and comparison["first"] == cf["parent"]
                and min(max(abs(dq), abs(y-r), abs(dq+y-r)) for dq in (x-q, x-q-28, x-q+28)) == 1
                and data["next_order"][0]["action"] == {**action, "type": "move"}
                and data["next_order"][1]["action"] == action, "unexpected movement test")
        for stage in ("next_order", "next_turn", "state"):
            p, q = (s if stage == "state" else s["state"] for s in data[stage])
            require({k for k in p if p[k] != q[k]} == {"log"}, "movement changed other fingerprints")
    else:
        require(comparison["gate"] == "family" and comparison["consequential"] == cf["parent"]
                and cf["action"] == effect["action"] and first["action"]["type"] == "end_turn"
                and first_request["prior_auto"]["source"] == "auto_single"
                and first_request["prior_auto"]["action"] == first["action"], "unexpected family test")
    base, alternate = data["summary"]
    capitals = fields(cf, "captures")["military_provenance"]
    cov = row["coverage"]
    return dict(**identity(row), first=comparison["first"], first_kind=first_request["kind"],
                first_effect=comparison["consequential"], chiefdom_turn=effect["turn"],
                switch_step=cf["parent"], switch_turn=cf["turn"], switch=cf["action"]["type"],
                **{k: int(comparison[k]) for k in (n+"_changed" for n in c.COMPARISONS)},
                capital_history_changed=int(capitals[0] != capitals[1]),
                changed_fields=" ".join(sorted(k for k in base if base[k] != alternate[k])),
                **{arm+"_"+field: result[field] for arm, result in
                   (("native", row["native"]), ("menu", base), ("toggle", alternate))
                   for field in ("winner", "verdict", "turn")},
                attacks=cov["requested"].get("attack", 0), covered=cov["covered"].get("attack", 0))


class Audit:
    def __init__(self):
        self.cases, self.misses, self.probes = [], [], []
        self.panels = defaultdict(list)

    def add(self, row, chain):
        events = chain["events"]
        req, invalid, actions = requests(events)
        require(len(invalid) == chain["counters"]["invalidated_producers"], "incomplete witnesses")
        self.cases.append(intervention(row, chain, req))
        self.misses.extend(melee(row, req, invalid, actions))
        self.panels[c.case(row["key"])[2]].append(row)
        if c.case(row["key"]) == (10028, 1, "fog"):
            self.probes = faith.local_trials(events)

    def files(self):
        require(len(self.probes) == 2, "missing historical probes")
        return {"interventions.csv": csv_bytes(self.cases), "melee.csv": csv_bytes(self.misses),
                "turn137.json": pretty(self.probes),
                "trajectories.json": pretty({k: trajectories.paired(rows) for k, rows in self.panels.items()})}


def reconstruct(archive):
    inventory(archive)
    study = archive / "integrated"
    root = study / "attempt"
    reports = root / "causes"
    run = reports / RUN / "run.json"
    require(c.sha(run) == c.sha(study / "attempt.preview/run.json") == RUN
            and c.sha(root / "ledger.jsonl") == LEDGER, "run or ledger mismatch")
    faith.check_archive(archive.parent / BASELINE / "baseline/turn137.jsonl")
    audit = Audit()
    verified = c.verify_report(root, observe=audit.add)
    require(c.same(verified, c.read(study / "dev/verified.json")["details"]), "release receipt mismatch")
    return {"run.json": run.read_bytes(), "report.md": (reports / "report.md").read_bytes(),
            "matrix.json": (reports / "matrix.json").read_bytes(), **audit.files()}


def key(row):
    return int(row["seed"]), int(row["seat"]), row["mode"]


def results(cases, arm):
    verdicts = Counter(x[arm + "_verdict"] for x in cases)
    wins = sum(x[arm + "_winner"] == x["seat"] for x in cases)
    undecided = sum(not x[arm + "_winner"] for x in cases)
    return dict(wins=wins, opponent_wins=len(cases)-wins-undecided, no_winner=undecided,
                military_wins=verdicts["0"], military_losses=verdicts["1"],
                cap_draws=verdicts["2"], peaceful_transfers=verdicts["4"])


def summarize(cases, misses, totals):
    """Count cases and distinct producers separately from missed requests."""
    failed = Counter(map(key, misses))
    require(all(int(x["attacks"])-int(x["covered"]) == failed[key(x)] for x in cases)
            and set(failed) <= set(map(key, cases)), "detached melee counts")
    for field in ("winner", "verdict"):
        require(all(x["menu_"+field] == x["toggle_"+field] for x in cases), f"changed {field}")
    require(len(misses) == totals["attack.missed"]
            and sum(int(x["attacks"]) for x in cases) == totals["requested.attack"]
            and sum(int(x["covered"]) for x in cases) == totals["covered.attack"]
            and all(x["capital_history_changed"] == "0" for x in cases), "inconsistent outcomes")
    purchases = [x for x in misses if x["origin"] == "buy"]
    require(len({(key(x), x["producer"]) for x in purchases}) == len(purchases),
            "purchase shared by multiple missed attacks")
    purchase_keys = set(map(key, purchases))
    won = {key(x) for x in cases if x["native_verdict"] == "0"}
    retained = {key(x) for x in cases if x["menu_verdict"] == "0"} & won
    no_miss = [x for x in cases if key(x) in won-retained and not failed[key(x)]]
    absent = [x for x in misses if x["historical"] == "unit_missing" and not x["observed_owner"]]
    require(all(x["real_error"] == x["view_error"] for x in misses), "clone disagreement")
    switches = {}
    for kind in ("move_to", "government"):
        group = [x for x in cases if x["switch"] == kind]
        switches[kind] = dict(cases=len(group),
                              **{k: sum(int(x[k]) for x in group) for k in group[0] if k.endswith("_changed")},
                              changed_keys=[key(x)[:2] for x in group if x["terminal_changed"] == "1"])
    return dict(cases=len(cases), native=results(cases, "native"), menu=results(cases, "menu"),
                native_military_wins_retained=len(retained),
                lost_native_military_wins_without_melee_misses=len(no_miss),
                no_miss_cases_without_attacks=sum(x["attacks"] == "0" for x in no_miss),
                no_miss_cases_attacks_covered=sum(int(x["covered"]) for x in no_miss),
                lost_native_military_wins_with_purchase_link=len((won-retained) & purchase_keys),
                first_chiefdom_turns=Counter(x["chiefdom_turn"] for x in cases),
                interventions=switches,
                melee=dict(requested=totals["requested.attack"], covered=totals["covered.attack"],
                           missed=len(misses), historical=Counter(x["historical"] for x in misses),
                           absent=len(absent), absent_origins=Counter(x["currency"] or x["origin"] for x in absent),
                           absent_with_visible_units=sum(x["visible"] == "1" and int(x["occupants"]) > 0
                                                         and x["city_target"] == "0" for x in absent),
                           city_targets=sum(int(x["city_target"]) for x in misses),
                           later_matching_births=sum(bool(x["later_actor"]) for x in absent)),
                projected_purchases=dict(producers=len(purchases), keys=len(purchase_keys),
                    maps=len({x["seed"] for x in purchases}), currency=Counter(x["currency"] for x in purchases),
                    earliest_missed_attack=min(int(x["turn"]) for x in purchases),
                    missed_attacks_from_turn_150=sum(int(x["turn"]) >= 150 for x in purchases),
                    government=Counter(x["government"] or "none" for x in purchases),
                    first_invalidated=Counter(x["first_invalidated_kind"] for x in purchases),
                    probes=Counter(x["purchase_probe"] or "not retained" for x in purchases),
                    prerequisites=Counter(x["prerequisites"] or "none" for x in purchases),
                    selected_roots=Counter(x["root"] for x in purchases)))


def summary(files):
    cases, misses = [list(csv.DictReader(io.StringIO(files[k].decode()))) for k in
                     ("interventions.csv", "melee.csv")]
    matrix = json.loads(files["matrix.json"])
    require([key(x) for x in cases] == [c.case(k) for k in c.keys()]
            and len({(key(x), x["step"]) for x in misses}) == len(misses)
            and set(map(key, misses)) <= set(map(key, cases)), "missing, duplicate or foreign keys")
    modes = {mode: summarize([x for x in cases if x["mode"] == mode],
                             [x for x in misses if x["mode"] == mode], totals)
             for mode, totals in matrix["modes"].items()}
    return pretty(dict(schema="av2.causes-review/1", run_sha256=RUN, inventory_sha256=ARCHIVE,
                       ledger_sha256=LEDGER, starts=matrix["constructor_receipt"]["starts"], modes=modes,
                       scope="development diagnosis", confirmation="HOLD", strategic_causality="unproven"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="also verify every original file and reconstruct all tables")
    args = parser.parse_args()
    names = {"matrix.json", "report.md", "run.json", "interventions.csv", "melee.csv",
             "turn137.json", "trajectories.json", "summary.json", "README.md", "verify.py"}
    for name, line in zip(sorted(names), (HERE/"SHA256SUMS").read_text().splitlines(), strict=True):
        require(line == f"{c.sha(HERE/name)}  {name}", f"changed {name}")
    require(c.sha(HERE/"run.json") == RUN and c.sha(HERE/"matrix.json") ==
            "112f09edb77bfb6660c0ddb41e3f40dca8e65f78efbe93cb1266f1c13ca087e7", "unexpected study")
    files = {name: (HERE/name).read_bytes() for name in names - {"README.md", "verify.py", "summary.json"}}
    require(summary(files) == (HERE/"summary.json").read_bytes(), "changed aggregate counts")
    trials = json.loads(files["turn137.json"])
    for trial, (buy, offset, attack, tail) in zip(trials, faith.anchors(), strict=True):
        require(c.same(faith.faith_support(trial["evidence"]), trial["result"])
                and c.same(trial["evidence"]["buy"], buy)
                and trial["offset"] == offset and trial["attack_offset"] == tail
                and trial["projected_birth"] == attack["unit"], "inconsistent local probe")
    print("Compact inventory and counts match across 200 cases, 971 missed attacks and two probes.")
    if args.archive:
        require(reconstruct(args.archive) == files, "archive reconstruction differs from compact evidence")
        print("Verified 419 files and reproduced all archived chains, reports and derived tables.")


if __name__ == "__main__":
    main()
