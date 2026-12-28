"""Offline compatibility check on three closed engineering runs. Never a study input."""
import argparse
from collections import Counter
from hashlib import sha256
from itertools import product
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from scripts.av2 import (causes, continuations, execution, interventions as iv, menu_trials,
                         screen_receipts as receipts, screen_replans, turn_receipts)
from scripts.av2.causes import require, same

TRIALS = "3bc1c7e344216c6926322842e8ac620147b6ee426ad71b09879fb548d4de2526"
EXECUTOR = "a36ae33f3696ff8246857230fa50a422f03a22aba79b778dcf35d3397a441842"
M = "engineering/release-01-28/attempt-01/"
F = "matched-02/av2_menu_trials/stdout.log"
U = "pairs-release-01/av2_replay_pairs/stdout.log"


def bind(root, archive, select):
    base = root / archive
    data = (base / "SHA256SUMS").read_bytes()
    require(sha256(data).hexdigest() == archive, "inventory commitment")
    for line in data.decode().splitlines():
        digest, name = line.split("  ", 1)
        if select(name):
            require(causes.sha(base / name) == digest, f"changed input {name}")
    return base


def replay(text):
    rows = [causes.decode(s.removeprefix("av2_replay_pairs case ")) for s in text.splitlines()
            if s.startswith("av2_replay_pairs case ")]
    schedule = (("U", "Basic", 0), ("U-no-endpoints", "Basic", 0), ("U-without-Q", "Basic", 0),
                ("U", "Random", 0), ("U", "Random", 1))
    for (seat, (name, opp, rep)), case in zip(product(range(2), schedule), rows, strict=True):
        row = case["row"]
        key = menu_trials.engineering_key(seat)
        if opp == "Random":
            seed = key["seed"]
            salt = ((0xb1 << 56) | (seed << 8) | (seat << 4) | rep) ^ seed ^ (1 - seat)
            key.update(opp=opp, replicate=rep, opponent_seed_salt=salt)
        require(same(row["key"], key) and row["variant"] == name and row["executor"] == "U"
                and row["run_sha256"] == "engineering-fixture", "wrong replay trial")
    return rows


def check_actions(played):
    # Only the short menu trial serializes the entire Event with json!(event).
    # Recover field order on a disposable value and verify its successful log.
    counts = Counter()
    for e in played:
        if e["status"] in ("terminal", "teacher_turn", "ai_batch") or e["refused"]:
            continue
        action = e["action"]
        before, seat = e["before"]["log"], e["seat"]
        restored = receipts._replay_action(action)
        require(same(action, restored) and receipts.boundary.log_after(before, [[seat, restored]]) == e["after"]["log"],
                "trial order hash")
        counts["verified"] += 1
        if receipts.boundary.log_after(before, [[seat, action]]) != e["after"]["log"]:
            counts[action["type"]] += 1
    return counts


def menu_frames(current):
    """Keep unmatched memory controls out of the matched denominator."""
    frames, excluded = [], Counter()
    for f in iv.diagnose(current)["records"]:
        if not f["zero_matched_memory"]:
            excluded["extra"] += 1
            excluded["recovered"] += f["recovered"]
            continue
        selected = f["selection"]
        witness = {k: f[k] for k in ("variant", "seed", "seat", "turn", "plan", "recovered")}
        witness.update(decision=selected and selected["decision"], action=selected and selected["action"])
        for role in ("legacy", "zero", "peer"):
            match = f[role]
            peer = {k: match[k] for k in ("relation", "source", "same_after", "action", "reason")
                    if k in match}
            if "proposal" in match:
                peer.update(continuations._choice_match(selected, match, f["proposal"]))
            witness[role] = peer
        frames.append(witness)
    require(len(frames) + excluded["extra"] == 38, "incomplete M frames")
    return dict(frames=frames, missing_matched_memory=excluded)


def planner_splits(current):
    """Compare budgets only up to the last shared decision opportunity."""
    histories = {key: iv.verified_transcript(case) for key, case in current.items()}

    def terminal(key):
        return next(e["after"] for e in current[key]["events"]
                    if e["arm"] != "N" and e["status"] == "terminal")

    def proposed(history, turn, plan):
        return [entry["action"] for entry in iv.proposal(history[1], turn, plan)]

    splits = []
    pairs = 0
    for key, observed in sorted(histories.items()):
        name, seed, seat = key
        if not name.startswith("M-V-"):
            continue
        pairs += 1
        peer = name.replace("M-V-", "M-R-"), seed, seat
        native_planner = histories[peer]
        first = iv.first_split(observed, native_planner)
        matched = first["relation"] == "matched_choices"
        require(matched == same(terminal(key), terminal(peer)), "unexpected R/V terminal agreement")
        if matched:
            continue
        i = first["decision"]
        v, r = observed[0][i], native_planner[0][i]
        turn, plan = v["turn"], v["plan"]
        scout = r["action"]
        queue = [dict(type="produce", city=scout["city"], item={"unit": item})
                 for item in ("builder", "scout", "slinger", "warrior")]
        require(first["relation"] == "different_choice" and name == f"M-V-{plan-1}-checkpoint"
                and observed[1][turn]["plans"] == plan and r["index"] == 2 and v["index"] == 0
                and same(iv.menu(v), [v["action"], *queue]) and scout == queue[1]
                and v["action"] == {"type": "end_turn"} and i >= 2
                and all(e["source"] == "learner_attempt" and not e["refused"] for e in (v, r))
                and same(current[key]["row"]["ttm"], current[peer]["row"]["ttm"]), "unexpected planner split")
        for choices, _ in (observed, native_planner):
            found, move = choices[i-2:i]
            require(found["action"]["type"] == "found_city" and move["action"]["type"] == "move"
                    and not (found["refused"] or move["refused"]) and found["turn"] == move["turn"] == turn
                    and scout in iv.menu(move), "missing post-founding Scout")
        for p in range(1, plan + 1):
            actions = proposed(native_planner, turn, p)
            require(scout in actions and actions[-1] == v["action"]
                    and scout not in proposed(observed, turn, p), "wrong proposal comparison")
        higher = f"M-V-{plan}-checkpoint", seed, seat
        extra = histories[higher]
        change = iv.first_split(observed, extra)
        require(change["relation"] == "different_choice" and change["decision"] <= i, "wrong budget split")
        j = change["decision"]
        same_prefix = j == i
        if same_prefix:
            require(all(same(proposed(extra, turn, p), proposed(observed, turn, p)) for p in range(1, plan + 1))
                    and iv.proposal(extra[1], turn, plan)[-1]["status"] == "production_opened"
                    and extra[0][i]["plan"] == plan + 1 and extra[0][i]["action"] == scout
                    and iv.first_split(extra, native_planner)["relation"] == "matched_choices"
                    and len(extra[0]) == 9 and same(terminal(higher), terminal(peer)), "unmatched refresh")
        splits.append(dict(seed=seed, seat=seat, budget=plan - 1, turn=turn, decision=i, city=scout["city"],
                           next_budget_first_change=j, old_choice=observed[0][j]["action"],
                           new_choice=extra[0][j]["action"], matched_refresh=same_prefix,
                           before=v["before"], v_status=iv.proposal(observed[1], turn, plan)[-1]["status"]))
    require(pairs == 16 and len(splits) == 5 and sum(s["matched_refresh"] for s in splits) == 2,
            "changed engineering planner controls")
    return dict(pairs=pairs, splits=splits)


def audit(root):
    trials = bind(root, TRIALS, lambda name: name in (U, F))
    release = bind(root, EXECUTOR, lambda name: name.startswith(M + "executor/")
                   or name in {M + f for f in ("protocol.json", "split.json", "coordinator-audit.json", "ledger.jsonl")})
    current = iv.audited_cases(release / M)
    menus = menu_trials.parse((trials / F).read_text())
    for (seat, name), sample in zip(product(range(2), menu_trials.LABELS), menus, strict=True):
        menu_trials.check_identity(sample["row"], seat, name)
    variants = iv.contrast_plan()["variants"]
    paths, history, totals, order = {}, {}, {}, Counter()
    direct = iv.native_paths()

    for source, cases in (("dispatcher", current.values()), ("menu_trial", menus),
                          ("replay_trial", replay((trials / U).read_text()))):
        counts = Counter()
        for case in cases:
            r, events = case["row"], case["events"]
            key, name = r["key"], r["variant"]
            require(key["study"] == "engineering" and key["max_turns"] == 3 and key["fog_honest"],
                    "not an engineering opening")
            settings = variants["M" if name == iv.LEGACY else name]
            native, played = events[:7], events[7:]
            # Exercise the native-only reader on unchanged engineering wire
            # data. These slices are never used as independent assignments.
            control = receipts.native_control(dict(key=key, native=r["native"],
                                                    native_detail=r["native_detail"], events=native))
            if source == "replay_trial":
                receipts.replay_receipts.validate_pair(r, settings, events)
                receipts._batches(r, "ttm", played)
                receipts._replay_logs(r, played)
            elif source == "dispatcher":
                receipts._menu(r, events, played, settings)
            else:
                turn_receipts.validate_path(r, events, settings)
                choices, reports = iv.transcript(case)
                execution.validate_reports(r, settings, reports)
                turn_receipts.validate(r, choices, reports, settings)
                execution.summarize([r], settings)
                receipts._menu_spend(played, key["seat"], r["ttm_detail"])
                order.update(check_actions(played))
                history[key["seat"], name] = choices, reports
            receipts._terminal(r, "ttm", r["executor"], played)
            require(same(native[0]["before"], played[0]["before"])
                    and (not key["seat"] or same(native[0]["after"], played[0]["after"])), "opening mismatch")
            stable = {k: v for k, v in r["native_detail"].items() if k not in ("cpu_ns", "wall_ns")}
            digest = sha256(causes.compact([r["native"], stable, native], sort=True)).hexdigest()
            origin = sha256(causes.compact(played[0]["before"], sort=True)).hexdigest()
            require(same(control, (key, origin, r["native"], digest)), "wrong native control commitments")
            slot = causes.compact(key, sort=True)
            require(paths.setdefault(slot, digest) == digest, "shared native trajectory changed")
            if key["opp"] == "Basic":
                iv.check_native_path(direct[key["seed"], key["seat"]], key, r["native"], native)
                counts["direct"] += 1
            counts.update(cases=1, events=len(events), decisions=r["coverage"]["decisions"],
                          replans=r["ttm_detail"]["replans"])
        totals[source] = dict(counts)

    def read(case):
        row = case["row"]
        return history[row["key"]["seat"], row["variant"]]

    comparisons = []
    for seat, name in product(range(2), menu_trials.PLANNERS):
        arms = {name, *continuations.controls(name).values()}
        group = {s["row"]["variant"]: s for s in menus
                 if s["row"]["key"]["seat"] == seat and s["row"]["variant"] in arms}
        result = continuations._paired(name, group, menu_trials.engineering_key(seat), read)
        cases, counts = screen_replans._compare_cases([result])
        comparisons.append(dict(variant=name, case=cases[0], comparisons=counts))

    require([totals[k]["cases"] for k in totals] == [36, 12, 10] and len(paths) == 8
            and len(set(paths.values())) == 8 and sum(t["direct"] for t in totals.values()) == 54,
            "missing or aliased controls")
    return dict(scope="engineering", promotion="HOLD", archives=[TRIALS, EXECUTOR],
                counts=totals, trial_order=order, native_paths=sorted(paths.values()),
                menu=menu_frames(current), paired=comparisons, planners=planner_splits(current))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="parent of the two immutable archive directories")
    args = parser.parse_args()
    observed = audit(args.root)
    require(same(observed, causes.read(HERE / "report.json")), "different engineering results")
    print("Verified 58 engineering records, including 54 direct control joins. Screen1 remains on HOLD.")
