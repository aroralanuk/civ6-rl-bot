"""AV2 map preflight, allowlists and use ledger. No simulator dependencies.

Run prepare once in a fresh campaign root. Use Roster.load(root).authorize()
before direct construction and VectorPlan before native vector operations.
"""

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path

from . import legacy_seeds as legacy
from .legacy_seeds import HERE, POLICY, ROOT, episode_seed, expand

BASE = "f5f79281e73f58de9de0bd2375b855b87bd73bd2"
PIN = "0e087d42e7e21ccba2bf941a528bf305fc9da50f"
FIXED = {r: expand(blocks) for r, blocks in POLICY["fixed"].items()}
SCREENS = dict(POLICY["ordered_counts"])
LEARNING = {r: range(*block) for r, block in POLICY["learning"].items()}
ROLES = set(FIXED) | set(SCREENS) | set(LEARNING)
MANIFEST = {"train": [100000, 999999], "dev": [10000, 10049],
            "blind": [20100, 20199], "blind_locked": True}
POLICY_HASH = sha256((HERE / "allocations.json").read_bytes()).hexdigest()
SPLIT_SCHEMA = "av2.split/1"
FIXTURE_SCHEMA = "av2.fixture/1"


def _encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _write(path, data):
    with path.open("xb") as f:
        f.write(data)


def _digest(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def allocate(denied, *, verified):
    """One sorted block per role. Legacy controls retain their original maps."""
    roles = {r: sorted(FIXED.get(r, ())) for r in ROLES}
    if not verified:
        return roles
    available = [s for s in range(*POLICY["screen"]) if s not in denied]
    offset = 0
    for role, count in SCREENS.items():
        roles[role] = available[offset:offset + count]
        if len(roles[role]) != count:
            raise ValueError("insufficient eligible screen and pilot maps")
        offset += count
    for role, block in LEARNING.items():
        eligible = [s for s in block if s not in denied]
        if len(eligible) < (1 if role == "engineering" else 64):
            raise ValueError(f"insufficient eligible {role} maps")
        roles[role].extend(eligible)
    return roles


def random_salt(role, seed, seat, replicate):
    """Salt for Random only. Basic always uses zero. Authorization is separate."""
    domains = {"screen1": 0xB1, "screen2": 0xB1, "extension": 0xB1,
               "pilot": 0xB2, "confirmation": 0xB3}
    if (any(type(x) is not int for x in (seat, replicate, seed)) or seat not in (0, 1)
            or replicate not in range(2 if role == "screen1" else 6)):
        raise ValueError("invalid Random key")
    if role == "dev" and seed in FIXED["dev"]:
        return replicate
    allowed = legacy.RESERVED if role == "confirmation" else range(*POLICY["screen"])
    if role not in domains or seed not in allowed:
        raise ValueError("invalid Random domain")
    word = (domains[role] << 56) | (seed << 8) | (seat << 4) | replicate
    return word ^ seed ^ (1 - seat)


def _validate_streams(roles):
    seen = set()
    for role in ("screen1", "screen2", "extension", "pilot", "confirmation"):
        for seed in roles.get(role, ()):
            for seat in (0, 1):
                for rep in range(2 if role == "screen1" else 6):
                    key = seed ^ random_salt(role, seed, seat, rep) ^ (1 - seat)
                    if key in seen:
                        raise ValueError("duplicate Random input")
                    seen.add(key)


class Roster:
    """Read-only membership view. Neither HOLD nor SEALED grants H access."""

    def __init__(self, document, denied, *, fixture=False):
        header = {"schema": FIXTURE_SCHEMA if fixture else SPLIT_SCHEMA, "base": BASE, "pin": PIN}
        if (set(document) != set(header) | {"roles", "confirmation", "policy_sha256", "exclusions_sha256"}
                or any(document[k] != v for k, v in header.items())
                or not _digest(document["exclusions_sha256"]) or not _digest(document["policy_sha256"])):
            raise ValueError("invalid split header")
        state = document["confirmation"]
        if (not isinstance(state, dict) or set(state) != {"state", "digest"}
                or not (state == {"state": "HOLD", "digest": None}
                        or state["state"] == "SEALED" and _digest(state["digest"]))):
            raise ValueError("invalid confirmation commitment")
        roles = document["roles"]
        if not isinstance(roles, dict) or set(roles) != ROLES:
            raise ValueError("missing or unknown role")
        self.document = document
        self._ids = {}
        seen = set()
        for role, seeds in roles.items():
            if (not isinstance(seeds, list) or any(type(s) is not int for s in seeds)
                    or seeds != sorted(set(seeds)) or not seen.isdisjoint(seeds)):
                raise ValueError(f"invalid, duplicate or overlapping {role} maps")
            seen.update(seeds)
            block = range(*POLICY["screen"]) if role in SCREENS else LEARNING.get(role, ())
            for seed in seeds:
                if role != "dev" and (not 100000 <= seed <= 999999 or seed in legacy.RESERVED):
                    raise ValueError("outside development training maps")
                if seed not in FIXED.get(role, ()) and (seed not in block or seed in denied):
                    raise ValueError(f"unavailable map for {role}")
            self._ids[role] = frozenset(seeds)
        _validate_streams(roles)

    @classmethod
    def load(cls, root, *, fixture=False):
        root = Path(root)
        split = (root / "split.json").read_bytes()
        doc = json.loads(split)
        evidence = (root / "exclusions.json").read_bytes()
        if (doc.get("exclusions_sha256") != sha256(evidence).hexdigest()
                or doc.get("policy_sha256") != POLICY_HASH):
            raise ValueError("unverified exclusions or policy")
        audit = json.loads(evidence)
        if (audit.get("source") == "fixture") != fixture:
            raise ValueError("fixture and campaign allocations cannot be interchanged")
        denied = set(audit["denied"])
        roster = cls(doc, denied, fixture=fixture)
        if doc["roles"] != allocate(denied, verified=_verified(audit)):
            raise ValueError("allocation does not match preflight")
        roster.split_hash = sha256(split).hexdigest()
        with (root / "ledger.jsonl").open("rb") as f:
            if f.readline() != _header(roster.split_hash):
                raise ValueError("uncommitted split")
        return roster

    def authorize(self, role, seed):
        if type(seed) is not int or seed not in self._ids.get(role, ()):
            raise ValueError(f"map denied for {role}")
        return seed


def check(root, role, seed):
    return Roster.load(root).authorize(role, seed)


@dataclass(frozen=True)
class Use:
    role: str
    seed: int
    kind: str = "game"
    row: int | None = None
    episode: int | None = None

    def validate(self, roster):
        roster.authorize(self.role, self.seed)
        if self.kind == "game":
            if self.row is not None or self.episode is not None:
                raise ValueError("unlabelled vector use")
        elif (self.kind not in ("constructor", "explicit", "implicit", "next_step", "refresh")
              or any(type(n) is not int or n < 0 for n in (self.row, self.episode))):
            raise ValueError("invalid vector use")
        if self.kind == "constructor" and (self.role, self.row, self.episode) != ("engineering", 0, 0):
            raise ValueError("invalid readback")


class VectorPlan:
    """Plan each vector operation before invoking it. Discard on native failure.

    Omitted rows in reset() are refreshed by Rust. Explicit resets also consume
    an episode. Call next_step() only for an intentional autoreset test.
    """

    def __init__(self, roster, role, rows, *, base=None, profile="domination_v2"):
        if type(rows) is not int or not 1 <= rows <= 65536 or role not in ROLES:
            raise ValueError("invalid vector")
        if profile not in ("domination_v2", "domination", "raw"):
            raise ValueError("only full-range profiles use this plan")
        self.roster, self.role, self.profile = roster, role, profile
        if base is None:
            approved = roster._ids["engineering"].intersection(LEARNING["engineering"])
            base = next((b for b in range(1000000) if episode_seed(b, 0, 0) in approved), None)
            if base is None:
                raise ValueError("no approved engineering readback")
        self.base = base
        readback = roster.authorize("engineering", episode_seed(base, 0, 0))
        self.constructor = Use("engineering", readback, "constructor", 0, 0)
        self._current = [None] * rows
        self._seen = {readback}
        self._verified = False

    def verify(self, manifest):
        self._verified = False
        expected = {"base": self.base, "allow_blind": False,
                    **{key: MANIFEST[key] for key in ("train", "dev", "blind")}}
        if (manifest.get("profile") != self.profile or manifest.get("civvis_commit") != PIN
                or manifest.get("num_envs") != len(self._current)
                or manifest.get("readback_seed") != self.constructor.seed
                or _encode(manifest.get("seeds")) != _encode(expected)):
            raise ValueError("unexpected vector manifest")
        self._verified = True

    def reset(self, selected):
        return self._plan(selected, auto=False)

    def next_step(self, finished):
        rows = dict.fromkeys(finished)
        if len(rows) != len(finished):
            raise ValueError("duplicate NEXT_STEP row")
        return self._plan(rows, auto=True)

    def _plan(self, selected, *, auto):
        if (not self._verified or not selected or
                any(type(i) is not int or i not in range(len(self._current)) for i in selected)):
            raise ValueError("unverified vector or invalid rows")
        uses = []
        for row, current in enumerate(self._current):
            if current is None and (auto or row not in selected):
                raise ValueError("row needs initial reset")
            if row not in selected:
                if not auto:
                    uses.append(Use(self.role, current.seed, "refresh", row, current.episode))
                continue
            episode = 0 if current is None else current.episode + 1
            seed = selected[row]
            kind = "explicit"
            if seed is None:
                seed = episode_seed(self.base, row, episode)
                kind = "next_step" if auto else "implicit"
                if seed in self._seen or seed in selected.values() or any(u.seed == seed for u in uses):
                    raise ValueError("duplicate implicit map")
            uses.append(Use(self.role, self.roster.authorize(self.role, seed), kind, row, episode))
        for use in uses:
            self._current[use.row] = use
            self._seen.add(use.seed)
        return uses


def _header(split_hash):
    return _encode({"event": "allocation", "split_sha256": split_hash}) + b"\n"


def _validate_use_row(row, roster):
    if (not isinstance(row, dict)
            or set(row) != {"role", "seed", "kind", "row", "episode"}
            or type(row["role"]) is not str
            or type(row["kind"]) is not str):
        raise ValueError("invalid ledger use")
    Use(**row).validate(roster)


class Ledger:
    """One reservation per case/shard ID, followed by its ordered observed uses."""

    def __init__(self, root, *, fixture=False):
        self.roster = Roster.load(root, fixture=fixture)
        self.path = Path(root) / "ledger.jsonl"

    def reserve(self, key, uses):
        self._update("plan", key, uses)

    def actual(self, key, uses):
        self._update("actual", key, uses)

    def reconcile(self):
        self._update("reconcile")

    def _update(self, event, key=None, uses=()):
        # A single lock covers replay, conflict detection, append and fsync.
        # O_APPEND and the header check prevent accidentally recreating a ledger.
        uses = tuple(uses)
        with os.fdopen(os.open(self.path, os.O_RDWR | os.O_APPEND), "r+b") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            previous = f.readline()
            if previous != _header(self.roster.split_hash):
                raise ValueError("ledger belongs to a different allocation")
            plans, actuals = {}, set()
            spent = False
            for line in f:
                entry = json.loads(line)
                if (not isinstance(entry, dict)
                        or set(entry) != {"event", "id", "uses", "previous"}
                        or line != _encode(entry) + b"\n"
                        or entry["previous"] != sha256(previous).hexdigest()):
                    raise ValueError("broken ledger chain")
                previous = line
                action, name, rows = entry["event"], entry["id"], entry["uses"]
                if not isinstance(name, str) or not name.strip() or not isinstance(rows, list):
                    raise ValueError("ledger violation")
                if action == "plan" and name not in plans and not spent and rows:
                    for row in rows:
                        _validate_use_row(row, self.roster)
                    plans[name] = rows
                elif (action == "actual" and name in plans and name not in actuals
                      and _encode(rows) == _encode(plans[name]) and not spent):
                    actuals.add(name)
                elif (action == "spent" and not spent and actuals == plans.keys()
                      and rows == []
                      and self.roster.document["confirmation"] == {"state": "SEALED", "digest": name}):
                    spent = True
                else:
                    raise ValueError("ledger violation")
            if event in ("reconcile", "spent") and actuals != plans.keys():
                raise ValueError("missing actual uses")
            if event == "reconcile":
                return
            if spent:
                raise ValueError("panel already spent")
            if not isinstance(key, str) or not key.strip():
                raise ValueError("missing case ID")
            if event == "plan" and (key in plans or not uses):
                raise ValueError("duplicate or empty reservation")
            rows = [asdict(u) for u in uses]
            if event == "actual" and (key in actuals or _encode(rows) != _encode(plans.get(key))):
                # Preserve a permanent discrepancy without publishing foreign IDs.
                event, rows = "violation", sha256(_encode(rows)).hexdigest()
            else:
                for use in uses:
                    use.validate(self.roster)
            record = {"previous": sha256(previous).hexdigest(), "event": event,
                      "id": key, "uses": rows}
            f.write(_encode(record) + b"\n")
            f.flush()
            os.fsync(f.fileno())
            if event == "violation":
                raise ValueError("actual use differs from plan")


def _panel(eligible):
    ids = set(eligible)
    if len(ids) < 500 or any(type(s) is not int or s not in legacy.RESERVED for s in ids):
        raise ValueError("insufficient or invalid confirmation pool")
    panel = sorted(ids, key=lambda s: (sha256(f"av2-confirm-1/{s}".encode()).digest(), s))[:500]
    _validate_streams({"confirmation": panel})
    return panel


def panel_digest(eligible):
    return sha256(_encode(_panel(eligible))).hexdigest()


def _verified(audit):
    if audit.get("source") == "fixture":
        return True
    return (audit.get("source") == "BASE" and audit.get("changed_schedules") == []
            and sha256(_encode(audit.get("replay"))).hexdigest() == legacy.REPLAY_SHA256
            and audit.get("task15") == legacy.HISTORICAL)


def _recovered(audit):
    replay = audit.get("replay", {})
    rust = set(replay.get("9015e26/env", ())) | set(replay.get("9015e26/domination", ()))
    groups = [rust, set(replay.get("9015e26/explicit", ())), set(replay.get("9015e26/implicit", ()))]
    return ([len(g.intersection(legacy.RESERVED)) for g in groups] == [7, 4, 2]
            and len(set.union(*groups).intersection(legacy.RESERVED)) == 13)


def _private_dir(root, directory):
    if directory is None:
        raise ValueError("independent custodian required")
    private = Path(directory).resolve(strict=True)
    if (private.is_relative_to(root.resolve()) or not private.is_dir()
            or private.stat().st_mode & 0o077 or private.stat().st_uid != os.getuid()):
        raise ValueError("use a separate custodian-owned 0700 directory")
    return private


def _seal(root, private, audit, exclusions_hash):
    hold = {"state": "HOLD", "digest": None}
    if private is None or not _verified(audit):
        return hold
    private = _private_dir(root, private)
    if audit["source"] == "fixture":
        eligible = range(800000, 800550)  # fabricated universe for integration tests
    else:
        if not _recovered(audit):
            return hold
        clearance = json.loads((private / "clearance.json").read_text())
        if (clearance.get("exclusions_sha256") != exclusions_hash
                or clearance.get("outcome_exposure_bounded") is not True
                or not legacy.checked_log(private / "engineering.jsonl", audit,
                                          clearance.get("engineering_ledger_sha256"))):
            return hold
        eligible = set(legacy.RESERVED).difference(audit["denied"])
        if len(eligible) < 500:
            return hold
    payload = _encode(_panel(eligible))
    _write(private / "roster.json", payload)
    return {"state": "SEALED", "digest": sha256(payload).hexdigest()}


def open_panel(root, custodian=None, *, fixture=False):
    """Task 51 only. Record irreversible access before the private runner reads IDs."""
    root = Path(root)
    ledger = Ledger(root, fixture=fixture)
    state = ledger.roster.document["confirmation"]
    if state["state"] != "SEALED":
        raise ValueError("confirmation HOLD")
    private = _private_dir(root, custodian)
    approval = json.loads((private / "approval.json").read_text())
    files = ("split.json", "freeze.json", "audit.json", "preconfirm.json", "bin/v2lab")
    expected = {name: sha256((root / name).read_bytes()).hexdigest() for name in files}
    if (approval != expected or expected["split.json"] != ledger.roster.split_hash
            or any(json.loads((root / name).read_text()).get("decision") != "PASS"
                   for name in ("audit.json", "preconfirm.json"))):
        raise ValueError("missing or stale approval")
    data = (private / "roster.json").read_bytes()
    if sha256(data).hexdigest() != state["digest"] or data != _encode(_panel(json.loads(data))):
        raise ValueError("invalid private roster")
    if (private / "spent.json").exists():
        raise ValueError("panel already spent")
    ledger._update("spent", state["digest"])
    _write(private / "spent.json", _encode(expected))


def _report(audit, split):
    roles = split["roles"]
    counts = audit.get("reserved_counts", {})
    replay = audit.get("replay", {})
    rust = set(replay.get("9015e26/env", ())) | set(replay.get("9015e26/domination", ()))
    state = split["confirmation"]["state"]
    recovered = "matched" if _recovered(audit) else "unverified"
    decision = "INCONCLUSIVE" if state == "HOLD" else "outcomes withheld"
    reason = audit.get("reason") or ("Independent clearance and checked legacy logs are required." if state == "HOLD"
                                    else "Only the private custodian holds the roster.")
    if audit["source"] != "BASE":
        return f"# AV2 exposure audit\n\n**Confirmation {state}.** {reason}\n"
    return f"""# AV2 exposure audit

**Confirmation {state} ({decision}).** {reason}
The proposed panel is a prospective outcome-withheld train panel. The December 12 full-train
fuzzer did not log every ID. Its corpus cannot establish pristine status.
No games were constructed by this audit.

The reference is {BASE} with simulator pin {PIN}.
There are {len(audit["changed_schedules"])} changed schedules relative to BASE.
The historical 13-ID inventory is **{recovered}**. The two Rust strategies
yielded {len(rust.intersection(legacy.RESERVED))} distinct reserved IDs (expected 7).
The three-step Hypothesis replay yielded {counts.get("9015e26/explicit", 0)} explicit
and {counts.get("9015e26/implicit", 0)} implicit reserved IDs (expected 4 and 2).
The isolated process exposes only the historical test to Hypothesis's local
constant collector. A changed replay digest disables all new allocations.
Every replayed ID, including the 64 menu cases, is excluded from new evidence.
The fixed historical controls remain available under their original roles.

There are {len(audit["denied"])} distinct legacy exclusions. The exclusion file
records generator inputs, code identities and map IDs. Ranges include potential
starts. Basic D owns the overlap with the early fog fixtures. Engineering covers
the remaining fog range, goldens, snapshots, wheel fixtures and fixed benchmarks.
The 50 determinism slots keep advancing until the last active slot ends.
The GIL loop is time-dependent. Run it and any variable or changed schedule in
a guarded disposable checkout before locking a panel.
The narrowed BASE probe blocks cover fit, evaluation and all fixture resets.
Do not assume a narrowed range for domination_v2.

## Public allocation

""" + "".join(f"- {r} has {len(ids)} maps.\n" for r, ids in sorted(roles.items()))


PROTOCOL = """# Independent custody protocol

Prepare with Python 3.12, numpy==2.5.5, hypothesis==6.178.0, pytest and the
cached locked Rust dependencies. The historical replay runs offline with one job.
Use a new run root per attempt. Treat fixture mode as synthetic only. Keep
exclusions.json, split.json and ledger.jsonl together and archive their hashes.
Run the read-only check with --root, --role and --seed. Reserve every case
before construction with Ledger.reserve(id, uses), then append observed Use
records via Ledger.actual(id, uses). Ledger.reconcile() requires exact coverage.
Use VectorPlan.constructor before creating the vector and verify its manifest
before reset. Preauthorize every explicit reset, refreshed peer and NEXT_STEP.
Random uses the B1 screen, B2 pilot and B3 confirmation domains. Basic uses zero.

For inherited checks, insert include!(absolute_path_to_legacy_guard_rs) as
a statement before EnvConfig::try_game_options builds options in a disposable
copy only. Cover any direct game construction using its seed as well. Verify
the guard and legacy-allow.u8 hashes before building. Give each job a fresh
empty AV2_LEGACY_LOG file. Check every logged attempt against its declared
schedule and the mask. Retain the logs, commands and source hashes. A denied
attempt, missing boundary or changed schedule requires a new preflight.
Never skip, shorten or substitute a required check.

An independent custodian must verify the 13 historical exclusions, the checked
engineering logs and absence of candidate, tuning, training, strategy or outcome
exposure. Preserve the uncertainty of the unlogged fuzzer. On any gap keep HOLD,
continue only on approved development controls and independently register a new
permitted train panel. Never substitute blind or retired maps.

Only after clearance, prepare a fresh root with --custodian pointing to a
separate private 0700 directory. Combine checked job logs into engineering.jsonl
there. In clearance.json record exclusions_sha256, engineering_ledger_sha256
for that file and the independent attestation outcome_exposure_bounded=true.
Confirm all hashes independently. Keep roster.json private. Its
commitment is SHA-256 of the compact JSON array without newline, taking the
first 500 eligible seeds in (SHA256("av2-confirm-1/" + decimal(seed)), seed)
order. No map swaps or public IDs.

Freeze the panel and analysis. After positive preconfirm.json and audit.json
(decision PASS), independently verify the signed release. Put approval.json
in the private directory mapping split.json, freeze.json, preconfirm.json,
audit.json and bin/v2lab to their exact SHA-256 digests. Set AV2_CUSTODIAN to
that directory and run custody open --root only for Task 51. The locked spent
event precedes release. The custodian passes the private roster to the frozen
runner once, reconciles private uses and retires on pass, failure or partial
disclosure. Resume only unread interrupted shards with unchanged identity and
recorded failure. Never open a replacement for the same attempt.
"""


def prepare(root, *, fixture=False, custodian=None):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    if (root / "split.json").exists() or (root / "exclusions.json").exists():
        raise FileExistsError("use a fresh campaign root")
    manifests = ROOT.parent / "manifests"
    if (json.loads((manifests / "splits.json").read_text()) != MANIFEST
            or (manifests / "civvis_pin.txt").read_text().strip() != PIN):
        raise ValueError("unexpected manifest or simulator pin")
    if fixture:
        audit = {"source": "fixture", "denied": sorted(set.union(*FIXED.values())),
                 "reason": "Synthetic fixture only."}
    else:
        try:
            audit = legacy.inventory(BASE, PIN)
        except (OSError, ImportError, ValueError, subprocess.CalledProcessError) as error:
            audit = {"source": "unknown", "reason": f"Preflight unavailable ({error}).",
                     "denied": sorted(set.union(*FIXED.values()))}
        if not _verified(audit):
            audit.setdefault("reason", "Changed schedules or generator output. Controls only.")
    evidence = _encode(audit) + b"\n"
    excluded = sha256(evidence).hexdigest()
    roles = allocate(set(audit["denied"]), verified=_verified(audit))
    _write(root / "exclusions.json", evidence)
    try:
        state = _seal(root, custodian, audit, excluded)
    except (ValueError, OSError):
        state = {"state": "HOLD", "digest": None}
    split = {"schema": FIXTURE_SCHEMA if fixture else SPLIT_SCHEMA, "base": BASE, "pin": PIN, "roles": roles,
             "confirmation": state, "exclusions_sha256": excluded, "policy_sha256": POLICY_HASH}
    Roster(split, set(audit["denied"]), fixture=fixture)
    payload = _encode(split) + b"\n"
    _write(root / "legacy-guard.rs", legacy.GUARD)
    _write(root / "legacy-allow.u8", legacy.guard_mask(audit))
    _write(root / "exposure.md", _report(audit, split).encode())
    _write(root / "custodian.md", PROTOCOL.encode())
    _write(root / "ledger.jsonl", _header(sha256(payload).hexdigest()))
    _write(root / "split.json", payload)
    return split


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare", "check", "reconcile", "open"):
        p = sub.add_parser(name)
        p.add_argument("--root", type=Path, required=True)
        if name in ("prepare", "open"):
            p.add_argument("--custodian", type=Path)
        if name == "prepare":
            p.add_argument("--fixture", action="store_true")
        if name == "check":
            p.add_argument("--role", choices=sorted(ROLES), required=True)
            p.add_argument("--seed", type=int, required=True)
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            split = prepare(args.root, fixture=args.fixture, custodian=args.custodian)
            print("confirmation", split["confirmation"]["state"])
            print("maps", {r: len(seeds) for r, seeds in sorted(split["roles"].items())})
        elif args.command == "check":
            print(args.role, check(args.root, args.role, args.seed))
        elif args.command == "reconcile":
            Ledger(args.root).reconcile()
        else:
            open_panel(args.root, args.custodian or os.environ.get("AV2_CUSTODIAN"))
    except (OSError, ValueError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
