"""Pair a single rechecked order on a fresh plan with its exact prior V1 history."""
import gzip
from hashlib import sha256

from . import accord, choice, continuation, deployment as d, earned, purchase_recheck as p
from .causes import ROOT, decode, require, same

TAG = "av2_retry case "
HISTORY = ROOT / "results/action_v2/purchase-88fdd96/receipts.txt.gz"
PURCHASES = "46f898528d3526b50dd0c58960d92ab5a5ae38d5dbe9013680d6edde71fb7525"
ARMS = ("stop", "scout", "full")


def extract(log):
    lines = [line for line in log.splitlines() if "av2_retry " in line]
    require(len(lines) == 6 and all(line.startswith(TAG) for line in lines), "missing or extra retry records")
    return "".join(line + "\n" for line in lines)


def _frames(run):
    ledger = run["report"]["ledger"]
    expected = []
    for plan in (1, 2):
        start = next((s["before"] for s in run["steps"] if s["selection"]["plan"] == plan), None)
        require(start is not None, "missing plan origin")
        requests = [dict(action=e["action"], target=None) for e in ledger
                    if e["plan"] == plan and e["status"] != "synthetic"]
        expected.append(dict(requests=requests, view=start["view"], overflow=False))
    require(same(run["frames"], expected) and run["report"]["overflows"] == 0,
            "different proposal, condition, origin or overflow")


def _controls():
    blob = gzip.decompress(HISTORY.read_bytes())
    require(sha256(blob).hexdigest() == PURCHASES, "changed purchase history")
    rows = [decode(line[len(p.TAG):]) for line in p.extract(blob.decode()).splitlines()]
    first = rows[0]
    require((first["seed"], first["seat"]) == (100123, 0) and not any(r["trials"] for r in rows[1:]),
            "wrong engineering opening")
    old = continuation.controls()[0]
    trials = iter(t for t in first["trials"] if t["variant"] == "V1")
    for branch, turn in p.DECISIONS:
        history, = [b for b in old["branches"] if b["branch"] == branch]
        decision, = [x for x in history["decisions"] if x["turn"] == turn]
        public = {}
        for mask in (3, 7):
            trial = next(trials, None)
            require(trial and (trial["branch"], trial["turn"], trial["mask"]) == (branch, turn, mask),
                    "wrong historical assignment")
            controls = {"stop": decision["trials"][2*mask+1], "scout": trial["scout"], "full": trial["full"]}
            for run in controls.values():
                accord._audit_steps(run, 0, public)
            yield branch, turn, mask, controls, public
    require(next(trials, None) is None, "extra historical assignments")


def _trial(case, arm, controls, public):
    from . import retry_steps
    control, run = controls[arm], case[arm]
    require(same(run["mask"], case["mask"]) and run["variant"] == "V1", "wrong retry setting")
    _frames(run)
    trial = {k: v for k, v in run.items() if k != "frames"}
    base = {k: v for k, v in trial.items() if k not in ("mask", "proofs", "work")}
    state = control["steps"][0]["before"]
    require(same([state["view"], state["turn"]], [case["view"], case["turn"]]), "detached origin")
    earned._turn(base, state, 0, "expanded", "V1", choice._first(control["report"]),
                 after_peace=None if arm == "stop" else p.CUT, after_repeat=True)
    accord._audit_steps(trial, 0, public)
    score = retry_steps.analyze(control, trial, arm)
    report = run["report"]
    require(report["rollbacks"] == 2 and report["prevented"] == 1, "lost rollback or retry")
    return dict(turn=case["turn"], mask=case["mask"], arm=arm, attempts=len(run["steps"]),
                cancelled=report["cancelled"], recovered=report["recovered"], **score)


def forecast(rows):
    stop = [r for r in rows if r["arm"] == "stop"]
    plots = [r for r in rows if r["arm"] == "scout" and r["turn"] == 57]
    builders = [r for r in rows if r["arm"] == "scout" and r["turn"] == 58]
    farms = [r for r in rows if r["arm"] == "full" and r["turn"] == 57]
    moves = [r for r in rows if r["arm"] == "full" and r["turn"] == 58]
    return dict(submitted=len(rows) == 18 and all(r["submitted"] for r in rows),
                queues=len(stop) == 6 and all(r["scout_queued"] for r in stop),
                plots=len(plots) == 4 and all(r["plot"] == [18, 4] and r["debit"] == 25 for r in plots),
                builders=len(builders) == 2 and all(r["birth"] is not None and r["debit"] == 108
                                                    for r in builders),
                farms=len(farms) == 4 and all(r["farm"] == [13 if r["branch"] == "blocked" else 14, 5]
                                                and r["action"]["unit"] == 7 for r in farms),
                movement=len(moves) == 2 and all(r["moved"] == 33 and r["destination"] == [16, 4]
                                                 for r in moves),
                gold=sum(r["debit"] for r in rows) == 316)


def verify(text):
    """Consume only the registered excerpt. The caller authenticates the entire run."""
    try:
        require(extract(text) == text, "unrelated retry material")
        rows, pairs = [], []
        for line, (branch, turn, mask, controls, public) in zip(text.splitlines(), _controls(), strict=True):
            case = decode(line[len(TAG):])
            d._fields(case, "turn view mask stop scout full")
            require(same([case["turn"], case["mask"]], [turn, mask]), "misordered retry comparison")
            for arm in ARMS:
                rows.append(dict(branch=branch, **_trial(case, arm, controls, public)))
                old, new = controls[arm], case[arm]
                pairs.append(dict(branch=branch, turn=turn, mask=mask, arm=arm, origin=case["view"],
                                  replan=new["frames"][1]["view"], work=new["work"],
                                  control_attempts=len(old["steps"]), control_cancelled=old["report"]["cancelled"],
                                  ledger=new["report"]["ledger"], prevented=new["report"]["prevented"],
                                  rollbacks=new["report"]["rollbacks"], automatic=len(new["automatic"]),
                                  synthetic=new["report"]["synthetic"], commits=new["report"]["commits"]))
        return dict(scope="engineering", promotion="HOLD", purchases_sha256=PURCHASES,
                    accord_sha256=continuation.ACCORD, rows=rows, pairs=pairs, forecast=forecast(rows))
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError(f"malformed retry comparison ({exc})") from exc
