"""No wheel, Git history, cargo, writable source tree or real panel required."""

import fcntl
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.av2 import custody as c
from scripts.av2 import legacy_seeds as legacy

sys.path.pop(0)


@pytest.fixture
def roster(tmp_path):
    c.prepare(tmp_path, fixture=True)
    return c.Roster.load(tmp_path, fixture=True)


def test_synthetic_allocations_cannot_authorize_campaigns(tmp_path):
    split = c.prepare(tmp_path, fixture=True)
    with pytest.raises(ValueError, match="fixture"):
        c.check(tmp_path, "pilot", split["roles"]["pilot"][0])
    with pytest.raises(ValueError, match="fixture"):
        c.Ledger(tmp_path)
    assert split["schema"] != "av2.split/1"  # Rust must also reject it.


def test_wire_format_and_boundaries(tmp_path, roster):
    doc = json.loads((tmp_path / "split.json").read_text())
    assert set(doc) == {
        "schema", "base", "pin", "roles", "confirmation", "exclusions_sha256", "policy_sha256"
    }
    assert doc["schema"] == "av2.fixture/1"
    assert doc["base"] == "f5f79281e73f58de9de0bd2375b855b87bd73bd2"
    assert doc["pin"] == "0e087d42e7e21ccba2bf941a528bf305fc9da50f"
    assert doc["confirmation"] == {"state": "HOLD", "digest": None}
    assert doc["exclusions_sha256"] == sha256((tmp_path / "exclusions.json").read_bytes()).hexdigest()
    assert doc["policy_sha256"] == sha256((ROOT / "scripts/av2/allocations.json").read_bytes()).hexdigest()
    roles = doc["roles"]
    assert set(roles) == {
        "dev", "calibration", "engineering", "screen1", "screen2", "extension",
        "pilot", "stress", "fit", "tune", "final",
    }
    assert roles["dev"] == list(range(10000, 10050))
    assert roles["calibration"] == list(range(300000, 300200))
    for seed in (100001, 100002, 100139, 300200, 400049, 500063, 750000):
        assert roster.authorize("engineering", seed) == seed
    all_ids = [s for ids in roles.values() for s in ids]
    assert len(set(all_ids)) == len(all_ids)
    assert all(ids == sorted(ids) for ids in roles.values())
    ordered = [roles[r] for r in ("screen1", "screen2", "extension", "pilot", "stress")]
    assert [len(ids) for ids in ordered] == [12, 40, 40, 100, 32]
    flat = [seed for ids in ordered for seed in ids]
    assert flat == sorted(flat)
    for role, start, stop in [("fit", 770000, 774000), ("tune", 774000, 776000),
                              ("final", 776000, 778000)]:
        assert len(roles[role]) >= 64
        assert all(start <= seed < stop for seed in roles[role])
    assert all(not 800000 <= s < 900000 for s in all_ids)


@pytest.mark.parametrize("role,seed", [
    ("dev", 9999), ("dev", 10050), ("engineering", 20000), ("dev", 20099),
    ("dev", 20100), ("engineering", 20199), ("calibration", 300200),
    ("engineering", 300199), ("engineering", 500064), ("fit", 774000),
    ("tune", 776000), ("final", 778000), ("fit", 10000), ("fit", 712000),
    ("engineering", 800000), ("confirmation", 899999), ("H", 800001),
    ("other", 100001), ("dev", 10000.0), ("engineering", True), ("dev", "10000"),
])
def test_denied_before_construction(roster, role, seed):
    with pytest.raises(ValueError):
        roster.authorize(role, seed)


@pytest.mark.parametrize("bad", [
    {"confirmation": {"state": "SEALED", "digest": None}},
    {"confirmation": {"state": "HOLD", "digest": "1" * 64}},
    {"confirmation": {"state": "SEALED", "digest": "A" * 64}},
    {"confirmation": {"state": "HOLD", "digest": None, "ids": []}},
    {"schema": "av2.split/2"}, {"base": "1" * 40}, {"pin": "0" * 40},
    {"roles": {}}, {"exclusions_sha256": "?" * 64}, {"extra": {}},
])
def test_invalid_manifest(roster, bad):
    with pytest.raises(ValueError):
        c.Roster({**roster.document, **bad}, set(), fixture=True)


def test_reject_overlap_duplicates_unsorted_and_legacy_burns(roster):
    for role, ids in [("engineering", [300000]), ("fit", [770001, 770001]),
                      ("screen1", [760002, 760001]), ("dev", [10000.0]),
                      ("pilot", roster.document["roles"]["screen1"]), ("H", [])]:
        doc = deepcopy(roster.document)
        doc["roles"][role] = ids
        with pytest.raises(ValueError):
            c.Roster(doc, set(), fixture=True)
    seed = roster.document["roles"]["pilot"][0]
    with pytest.raises(ValueError):
        c.Roster(roster.document, {seed}, fixture=True)


def test_unknown_provenance_keeps_only_controls():
    roles = c.allocate(set(), verified=False)
    assert roles["dev"] and roles["calibration"] and 100001 in roles["engineering"]
    assert not any(roles[r] for r in ("screen1", "screen2", "extension", "pilot",
                                     "stress", "fit", "tune", "final"))
    assert not any(778000 <= s < 780000 for s in roles["engineering"])


@pytest.mark.parametrize("source", ["BASE", "unknown"])
def test_unverified_schedule_cannot_expand_legacy_mask(tmp_path, monkeypatch, source):
    # Synthetic pilot/fit maps from a prior preflight are newly reported by
    # the changed schedule. Even an honest report cannot authorize them.
    prior = c.prepare(tmp_path / "prior", fixture=True)["roles"]
    changed = [prior[r][0] for r in ("pilot", "fit", "engineering")]
    changed.extend([100139, prior["engineering"][-1]])
    audit = dict(source=source, changed_schedules=[], task15=legacy.HISTORICAL,
                 replay={"new": changed}, denied=sorted(set(changed)), protected_only=[100139])
    monkeypatch.setattr(legacy, "inventory", lambda base, pin: audit)
    root = tmp_path / "changed"
    split = c.prepare(root)
    assert split["roles"] == c.allocate(set(), verified=False)
    mask = (root / "legacy-allow.u8").read_bytes()
    assert mask[100000] == 1
    assert sum(mask) == 1
    assert all(mask[seed] == 0 for seed in changed if seed != 100000)
    assert json.loads((root / "exclusions.json").read_bytes())["denied"] == sorted(set(changed))


def test_exposures_removed_before_ordered_allocation():
    burns = {760000, 760012, 770000, 774000, 776000, 778000}
    roles = c.allocate(burns, verified=True)
    assert roles["screen1"] == [*range(760001, 760012), 760013]
    assert burns.isdisjoint(s for ids in roles.values() for s in ids)
    with pytest.raises(ValueError):
        c.allocate(set(range(760000, 770000)), verified=True)


def test_known_c5_vectors_and_bounds():
    assert legacy.episode_seed(0, 0, 0) == 607535
    assert legacy.episode_seed(42, 3, 1) == 687070
    assert legacy.episode_seed(42, 5, 50) == 967240
    assert legacy.episode_seed(219, 0, 0, (712000, 729999)) == 722609
    for args in [(-1, 0, 0), (1 << 64, 0, 0), (0, -1, 0), (0, 0, -1)]:
        with pytest.raises(ValueError):
            legacy.episode_seed(*args)
    old = legacy.c5_stream(0, 32, 10000) | legacy.c5_stream(1 << 63, 32, 10000)
    assert len(old) == 458045
    assert [len(old.intersection(range(a, b))) for a, b in
            [(760000, 770000), (770000, 780000), (800000, 900000)]] == [5181, 5023, 50939]


def test_legacy_inventory_includes_late_completed_slots_and_wheel():
    ids = legacy.bounded_uses()
    for base, row, episode in [(0, 49, 100), (0, 63, 0), (1 << 63, 31, 9999),
                               (42, 3, 1), (7, 0, 0), (47, 2, 2), (100600, 7, 300),
                               (535278, 1, 1)]:
        assert legacy.episode_seed(base, row, episode) in ids
    assert {100139, 100249, 300255, 400049, 500063, 722609, 748609, 759999} <= ids


def manifest(base, rows):
    return {"civvis_commit": c.PIN, "profile": "domination_v2", "num_envs": rows,
            "seeds": {"base": base, "train": [100000, 999999], "dev": [10000, 10049],
                      "blind": [20100, 20199], "allow_blind": False},
            "readback_seed": legacy.episode_seed(base, 0, 0)}


def test_probe_before_reset_and_manifest_verification(roster):
    with pytest.raises(ValueError):
        c.VectorPlan(roster, "fit", 2, base=0)
    plan = c.VectorPlan(roster, "fit", 2)
    assert plan.constructor.role == "engineering"
    assert 778000 <= plan.constructor.seed < 780000
    with pytest.raises(ValueError):
        plan.reset({0: 770001, 1: 770002})
    for key, value in [("readback_seed", 607535), ("profile", "probe_hills"),
                       ("num_envs", 1), ("civvis_commit", "wrong")]:
        with pytest.raises(ValueError):
            plan.verify({**manifest(plan.base, 2), key: value})
    for key, value in [("allow_blind", True), ("base", 0), ("train", [712000, 729999])]:
        bad = manifest(plan.base, 2)
        bad["seeds"][key] = value
        with pytest.raises(ValueError):
            plan.verify(bad)
    plan.verify(manifest(plan.base, 2))
    a, b = roster.document["roles"]["fit"][:2]
    for bad in [{0: a}, {0: a, 1: 100001}, {0: a, 1: 750000}, {0: a, 1: None}]:
        with pytest.raises(ValueError):
            plan.reset(bad)
    assert [u.episode for u in plan.reset({0: a, 1: b})] == [0, 0]
    refresh, reset = plan.reset({1: a})
    assert (refresh.kind, refresh.seed, refresh.episode) == ("refresh", a, 0)
    assert (reset.kind, reset.seed, reset.episode) == ("explicit", a, 1)


def test_next_step_advances_after_explicit_reset_and_rejects_reuse(roster):
    def vector():
        plan = c.VectorPlan(roster, "engineering", 2, base=535278)
        plan.verify(manifest(plan.base, 2))
        return plan

    plan = vector()
    assert plan.constructor.seed == 750479
    plan.reset({0: 750001, 1: 750002})
    assert [u.seed for u in plan.next_step([0, 1])] == [759755, 754743]
    with pytest.raises(ValueError):
        plan.next_step([0])
    plan = vector()
    plan.reset({0: 750001, 1: 759755})
    with pytest.raises(ValueError, match="duplicate"):
        plan.next_step([0])
    with pytest.raises(ValueError, match="duplicate"):
        plan.next_step([1, 1])


def test_domains_and_pairing():
    inputs = {c.random_salt("confirmation", s, seat, r) ^ s ^ (1 - seat)
              for s in range(800000, 800500) for seat in range(2) for r in range(6)}
    assert len(inputs) == 6000 and {x >> 56 for x in inputs} == {0xB3}
    for role, domain in [("screen1", 0xB1), ("screen2", 0xB1), ("extension", 0xB1), ("pilot", 0xB2)]:
        assert c.random_salt(role, 760001, 1, 1) == ((domain << 56) | (760001 << 8) | 17) ^ 760001
    assert c.random_salt("dev", 10000, 0, 5) == 5
    for args in [("pilot", 760000, 2, 0), ("screen1", 760000, 1, 2),
                 ("screen2", 760000, 0, 6), ("fit", 770000, 0, 0)]:
        with pytest.raises(ValueError):
            c.random_salt(*args)


def test_locked_plan_and_actual_reconciliation(tmp_path, roster):
    ledger = c.Ledger(tmp_path, fixture=True)
    uses = [c.Use("dev", 10000)]
    with pytest.raises(ValueError):
        ledger.reserve("foreign", [c.Use("dev", 100001)])

    def reserve(_):
        try:
            c.Ledger(tmp_path, fixture=True).reserve("shard", uses)
            return True
        except ValueError:
            return False

    with ThreadPoolExecutor(4) as workers:
        assert sum(workers.map(reserve, range(4))) == 1
    with pytest.raises(ValueError, match="missing"):
        ledger.reconcile()
    before = (tmp_path / "ledger.jsonl").read_bytes()
    ledger.actual("shard", uses)
    ledger.reconcile()
    assert (tmp_path / "ledger.jsonl").read_bytes().startswith(before)
    with pytest.raises(ValueError):
        ledger.actual("shard", uses)
    with pytest.raises(ValueError):
        ledger.reconcile()


@pytest.mark.parametrize("state,error", [
    ("matched", None), ("pending", "missing actual uses"), ("quarantined", "ledger violation"),
])
def test_reconcile_frozen_ledger(tmp_path, roster, monkeypatch, state, error):
    ledger = c.Ledger(tmp_path, fixture=True)
    uses = [c.Use("dev", 10000)]
    ledger.reserve("case", uses)
    if state == "matched":
        ledger.actual("case", uses)
    elif state == "quarantined":
        with pytest.raises(ValueError, match="actual use differs"):
            ledger.actual("case", [c.Use("dev", 10001)])
    ledger.path.chmod(0o444)
    before = ledger.path.read_bytes()

    # Privileged users can still open a 0444 file for writing.
    flock = fcntl.flock
    locks = []

    def record_lock(f, operation):
        flags = fcntl.fcntl(f, fcntl.F_GETFL)
        locks.append((flags & (os.O_ACCMODE | os.O_APPEND), operation))
        return flock(f, operation)

    monkeypatch.setattr(fcntl, "flock", record_lock)
    if error is None:
        ledger.reconcile()
    else:
        with pytest.raises(ValueError, match=error):
            ledger.reconcile()
    assert locks == [(os.O_RDONLY, fcntl.LOCK_SH)]
    assert ledger.path.read_bytes() == before
    assert ledger.path.stat().st_mode & 0o777 == 0o444


@pytest.mark.parametrize("key", ["unplanned", None, "", "   ", ["bad"], 123, "\ud800"])
def test_unplanned_actual_quarantines_ledger(tmp_path, roster, key):
    ledger = c.Ledger(tmp_path, fixture=True)
    prior = ledger.path.read_bytes()
    with pytest.raises(ValueError, match="actual use differs"):
        ledger.actual(key, [c.Use("dev", 10000)])
    violation = json.loads(ledger.path.read_bytes().removeprefix(prior))
    assert violation["event"] == "violation"
    assert violation["previous"] == sha256(prior).hexdigest()
    assert violation["id"] == "redacted"
    assert violation["uses"] == sha256(c._encode([asdict(c.Use("dev", 10000))])).hexdigest()
    with pytest.raises(ValueError):
        ledger.reconcile()
    with pytest.raises(ValueError):
        c.Roster.load(tmp_path, fixture=True)


@pytest.mark.parametrize("bad", [None, [None], [{"seed": 10000}], [c.Use("dev", float("nan"))]])
def test_unreadable_actual_use_quarantines_ledger(tmp_path, roster, bad):
    ledger = c.Ledger(tmp_path, fixture=True)
    good = [c.Use("dev", 10000)]
    ledger.reserve("case", good)
    with pytest.raises(ValueError, match="actual use differs"):
        ledger.actual("case", bad)
    with pytest.raises(ValueError, match="ledger violation"):
        ledger.actual("case", good)
    with pytest.raises(ValueError, match="ledger violation"):
        c.Roster.load(tmp_path, fixture=True)


def test_invalid_reservation_does_not_consume_or_quarantine(tmp_path, roster):
    ledger = c.Ledger(tmp_path, fixture=True)
    before = ledger.path.read_bytes()
    with pytest.raises(ValueError, match="missing case ID"):
        ledger.reserve(" ", [c.Use("dev", 10000)])
    ledger.reconcile()
    assert before == ledger.path.read_bytes()


def test_interrupted_actual_iterator_quarantines_ledger(tmp_path, roster):
    ledger = c.Ledger(tmp_path, fixture=True)
    use = c.Use("dev", 10000)
    ledger.reserve("case", [use])

    def partial():
        yield use
        raise OSError("short read")

    with pytest.raises(ValueError, match="actual use differs"):
        ledger.actual("case", partial())
    with pytest.raises(ValueError, match="ledger violation"):
        ledger.reconcile()


def test_ledger_rejects_matched_but_unallocated_plan_and_actual(tmp_path, roster):
    ledger = c.Ledger(tmp_path, fixture=True)
    uses = [c.Use("dev", 10000)]
    ledger.reserve("game", uses)
    # An open plan is allowed during dispatch. Reconciliation must still wait.
    c.Roster.load(tmp_path, fixture=True)
    ledger.actual("game", uses)
    path = tmp_path / "ledger.jsonl"
    header, plan, actual = path.read_bytes().splitlines(keepends=True)
    bad = plan.replace(b'"seed":10000', b'"seed":100123')
    actual = {**json.loads(actual), "previous": sha256(bad).hexdigest(),
              "uses": json.loads(bad)["uses"]}
    path.write_bytes(header + bad + c._encode(actual) + b"\n")
    with pytest.raises(ValueError):
        ledger.reconcile()


def test_unexpected_actual_cannot_be_silently_replaced(tmp_path, roster):
    ledger = c.Ledger(tmp_path, fixture=True)
    ledger.reserve("case", [c.Use("dev", 10001)])
    with pytest.raises(ValueError):
        ledger.actual("case", [c.Use("dev", 10002)])
    with pytest.raises(ValueError):
        ledger.reconcile()
    with pytest.raises(ValueError):
        ledger.actual("case", [c.Use("dev", 10001)])


def test_read_only_check_tamper_and_no_overwrite(tmp_path, roster):
    before = {p: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
    c.Roster.load(tmp_path, fixture=True).authorize("dev", 10000)
    with pytest.raises(ValueError):
        c.Roster.load(tmp_path, fixture=True).authorize("pilot", 10000)
    with pytest.raises(FileExistsError):
        c.prepare(tmp_path, fixture=True)
    assert all(p.read_bytes() == data for p, data in before.items())
    (tmp_path / "exclusions.json").write_text("{}")
    with pytest.raises(ValueError):
        c.Roster.load(tmp_path, fixture=True)


def test_hold_and_synthetic_commitment_never_publish_panel(tmp_path, roster):
    with pytest.raises(ValueError, match="HOLD"):
        c.open_panel(tmp_path, fixture=True)
    eligible = set(range(800000, 800550))
    ordered = sorted(eligible, key=lambda s: (sha256(f"av2-confirm-1/{s}".encode()).digest(), s))
    expected = sha256(json.dumps(ordered[:500], separators=(",", ":")).encode()).hexdigest()
    assert c.panel_digest(eligible) == expected
    with pytest.raises(ValueError):
        c.panel_digest(ordered[:499] + [ordered[0]])
    with pytest.raises(ValueError):
        c.panel_digest(ordered[:499] + [900000])
    doc = {**roster.document, "confirmation": {"state": "SEALED", "digest": expected}}
    sealed = c.Roster(doc, set(), fixture=True)
    with pytest.raises(ValueError):
        sealed.authorize("confirmation", ordered[0])


def test_unknown_or_changed_provenance_blocks_selection():
    for audit in ({}, {"source": "other"}, {"source": "BASE", "changed_schedules": ["menu.rs"]}):
        assert not c._verified(audit)


def test_synthetic_private_access_requires_frozen_approval_and_spends_once(tmp_path):
    # A mock panel uses a small artificial eligibility set. Never read the real ledger.
    root, private = tmp_path / "fixture", tmp_path / "mock-custodian"
    private.mkdir(mode=0o700)
    c.prepare(root, fixture=True, custodian=private)
    doc = c.Roster.load(root, fixture=True).document
    assert doc["confirmation"]["state"] == "SEALED"
    panel = json.loads((private / "roster.json").read_text())
    assert len(panel) == len(set(panel)) == 500
    assert c.panel_digest(panel) == doc["confirmation"]["digest"]
    assert all(str(seed) not in (root / "split.json").read_text() for seed in panel)
    with pytest.raises(ValueError):
        c.open_panel(root, fixture=True)
    (root / "bin").mkdir()
    for name in ("freeze.json", "audit.json", "preconfirm.json", "bin/v2lab"):
        (root / name).write_text('{"decision":"PASS"}')
    with pytest.raises((FileNotFoundError, ValueError)):
        c.open_panel(root, private, fixture=True)
    digests = {name: sha256((root / name).read_bytes()).hexdigest() for name in
               ("split.json", "freeze.json", "audit.json", "preconfirm.json", "bin/v2lab")}
    (private / "approval.json").write_text(json.dumps(digests))
    (root / "bin/v2lab").write_text("stale")
    with pytest.raises(ValueError):
        c.open_panel(root, private, fixture=True)
    (root / "bin/v2lab").write_text('{"decision":"PASS"}')
    with pytest.raises(ValueError, match="fixture"):
        c.open_panel(root, private)
    c.open_panel(root, private, fixture=True)
    with pytest.raises((ValueError, FileExistsError)):
        c.open_panel(root, private, fixture=True)
    ledger = (root / "ledger.jsonl").read_text()
    assert "spent" in ledger and all(str(s) not in ledger for s in panel)
    with pytest.raises(ValueError):
        c.Roster.load(root, fixture=True)


def test_public_files_do_not_expose_private_exclusions_or_guard(tmp_path, monkeypatch):
    # Fabricated exposures, including a case in the reserved range. No generator.
    audit = {"source": "unknown", "denied": [100001, 800123, 800234],
             "protected_only": [800234], "replay": {"example": [800123]},
             "new_private_field": [800123],
             "reason": "Test only."}
    monkeypatch.setattr(legacy, "inventory", lambda base, pin: audit)
    c.prepare(tmp_path)
    for path in tmp_path.iterdir():
        if path.suffix != ".u8":
            assert not any(str(s) in path.read_text() for s in (800123, 800234)), path
    mask = (tmp_path / "legacy-allow.u8").read_bytes()
    assert not any(mask[800000:900000]) and mask[100001] == 1
    doc = json.loads((tmp_path / "exclusions.json").read_bytes())
    assert doc["replay_sha256"] == sha256(c._encode(audit["replay"])).hexdigest()
    assert doc["denied"] == [100001]


def test_private_draw_is_reproducible_only_with_the_committed_input(tmp_path):
    # All membership checks here use the fixture's fabricated 550-element set.
    results = []
    for i, token in enumerate((b'a' * 32, b'b' * 32, b'a' * 32)):
        root, private = tmp_path / str(i), tmp_path / f"mock-{i}"
        private.mkdir(mode=0o700)
        (private / "draw.bin").write_bytes(token)
        split = c.prepare(root, fixture=True, custodian=private)
        assert split["confirmation"]["state"] == "SEALED"
        results.append((split, (private / "roster.json").read_bytes()))
        for path in root.iterdir():
            raw = path.read_bytes()
            assert token not in raw and token.hex().encode() not in raw
        public = json.loads((root / "exclusions.json").read_bytes())
        assert public["draw_commitment"] == sha256(token).hexdigest()
    assert results[0] == results[2] and results[0][1] != results[1][1]
    assert results[0][0]["roles"] == results[1][0]["roles"]


def test_short_private_draw_cannot_seal(tmp_path):
    private = tmp_path / "mock"
    private.mkdir(mode=0o700)
    (private / "draw.bin").write_bytes(b"short")
    split = c.prepare(tmp_path / "public", fixture=True, custodian=private)
    assert split["confirmation"]["state"] == "HOLD"
    assert not (private / "roster.json").exists()


def test_sealing_requires_matching_private_registration_and_checked_logs(tmp_path, monkeypatch):
    # Exercise the real two-pass checks over an entirely fabricated inventory.
    monkeypatch.setattr(legacy, "RESERVED", range(800000, 800550))
    monkeypatch.setattr(c, "_verified", lambda _: True)
    monkeypatch.setattr(c, "_recovered", lambda _: True)
    root, private = tmp_path / "public", tmp_path / "mock"
    private.mkdir(mode=0o700)
    draw = b"x" * 32
    audit = {"source": "BASE", "denied": [100001, 800123]}
    public_hash = sha256(c._encode(c._public_audit(audit, draw)) + b"\n").hexdigest()

    def seal(token=draw):
        return c._seal(root, private, audit, public_hash, token)

    assert seal()["state"] == "HOLD"
    assert (private / "legacy-allow.u8").read_bytes()[800123] == 1
    raw = (private / "exclusions.json").read_bytes()
    assert json.loads(raw) == audit
    registration = {"method": c.DRAW_METHOD, "base": c.BASE, "policy_sha256": c.POLICY_HASH,
                    "draw_commitment": sha256(draw).hexdigest()}
    (private / "registration.json").write_bytes(c._encode(registration))
    assert seal()["state"] == "HOLD"
    log = b'{"seed":100001,"allowed":true}\n'
    clearance = {"exclusions_sha256": public_hash, "private_exclusions_sha256": sha256(raw).hexdigest(),
                 "registration_sha256": c._hash(registration), "outcome_exposure_bounded": True,
                 "engineering_ledger_sha256": sha256(log).hexdigest()}
    (private / "clearance.json").write_bytes(c._encode(clearance))
    (private / "engineering.jsonl").write_bytes(log + log)
    assert seal()["state"] == "HOLD"
    (private / "engineering.jsonl").write_bytes(log)
    assert seal(b"y" * 32)["state"] == "HOLD"
    assert not (private / "roster.json").exists()
    state = seal()
    panel = json.loads((private / "roster.json").read_bytes())
    assert len(set(panel)) == 500 and 800123 not in panel
    assert state == {"state": "SEALED", "digest": c.panel_digest(panel)}


def test_insecure_private_directory_holds_without_disclosure(tmp_path):
    private = tmp_path / "mock"
    private.mkdir()
    private.chmod(0o755)
    split = c.prepare(tmp_path / "public", fixture=True, custodian=private)
    assert split["confirmation"]["state"] == "HOLD"
    assert not list(private.iterdir())


def test_ledger_rejects_truncated_tail_and_rebound_manifest(tmp_path, roster):
    ledger = c.Ledger(tmp_path, fixture=True)
    ledger.reserve("job", [c.Use("engineering", 100139)])
    with (tmp_path / "ledger.jsonl").open("ab") as f:
        f.write(b'{"event":"actual"')
    with pytest.raises(ValueError):
        ledger.reconcile()
    doc = roster.document
    doc["confirmation"] = {"state": "SEALED", "digest": "a" * 64}
    (tmp_path / "split.json").write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        c.Roster.load(tmp_path, fixture=True)


def test_ledger_replay_validates_actual_types(tmp_path, roster):
    ledger = c.Ledger(tmp_path, fixture=True)
    uses = [c.Use("engineering", 100001, "explicit", row=1, episode=0)]
    ledger.reserve("test", uses)
    ledger.actual("test", uses)
    path = tmp_path / "ledger.jsonl"
    head, plan, actual = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(head + plan + actual.replace(b'"row":1', b'"row":true'))
    with pytest.raises(ValueError):
        ledger.reconcile()


def test_disposable_legacy_guard_allowlist(tmp_path, roster):
    mask = (tmp_path / "legacy-allow.u8").read_bytes()
    assert len(mask) == 1000000
    assert all(mask[s] == 1 for s in (100001, 100139, 400049, 500063, 750000))
    assert not any(mask[20000:20200])
    for role in ("screen1", "pilot", "fit", "tune", "final"):
        assert not any(mask[s] for s in roster.document["roles"][role])
    assert "include_bytes!" in (tmp_path / "legacy-guard.rs").read_text()


def test_replay_requires_original_tuple_and_generator_identity():
    # The number of menu cases alone cannot verify a changed Hypothesis stream.
    audit = {"source": "BASE", "changed_schedules": [], "task15": legacy.HISTORICAL,
             "replay": {"base/menu": [100001] * 64}}
    assert not c._verified(audit)
    replay = {"9015e26/env": [*range(800000, 800004)],
              "9015e26/domination": [*range(800004, 800007)],
              "9015e26/explicit": [*range(800007, 800011)],
              "9015e26/implicit": [800011, 800012]}
    assert c._recovered({"replay": replay})
    replay["9015e26/implicit"][1] = 800000
    assert not c._recovered({"replay": replay})


def test_reserved_uses_cannot_bypass_membership_with_an_iterator(tmp_path, roster):
    ledger = c.Ledger(tmp_path, fixture=True)
    with pytest.raises(ValueError):
        ledger.reserve("iterator", iter([c.Use("fit", 100001)]))
    with pytest.raises(ValueError):
        ledger.reserve("empty", iter([]))
    with pytest.raises(ValueError):
        ledger.reserve("unknown", [c.Use("engineering", 100001, "unknown")])
    with pytest.raises(ValueError):
        ledger.reserve("rowless", [c.Use("engineering", 100001, "implicit")])
    with pytest.raises(ValueError):
        c.VectorPlan(roster, "fit", 1, profile="probe_hills")


def test_missing_replay_prerequisite_yields_diagnostic_hold(tmp_path, monkeypatch):
    def unavailable(base, pin):
        raise FileNotFoundError("missing generator")

    monkeypatch.setattr(legacy, "inventory", unavailable)
    doc = c.prepare(tmp_path)
    assert doc["confirmation"] == {"state": "HOLD", "digest": None}
    assert not doc["roles"]["pilot"]
    assert c.check(tmp_path, "dev", 10000) == 10000
    assert "missing generator" in (tmp_path / "exposure.md").read_text()


def test_engineering_evidence_must_be_nonempty_complete_and_reserved(tmp_path):
    audit = {"denied": [100001, 678901], "protected_only": [678901]}
    log = tmp_path / "engineering.jsonl"
    good = b'{"seed":100001,"allowed":true}\n'
    log.write_bytes(good)
    assert legacy.checked_log(log, audit, sha256(good).hexdigest())
    assert not legacy.checked_log(log, audit, "a" * 64)
    for bad in (b"", good.rstrip(), b'{"seed":100001,"allowed":false}\n',
                b'{"seed":678901,"allowed":true}\n', b'{"seed":770001,"allowed":true}\n'):
        log.write_bytes(bad)
        assert not legacy.checked_log(log, audit, sha256(bad).hexdigest())


def test_changed_schedules_guard_blocks_otherwise_valid_base_audit(tmp_path, monkeypatch):
    replay = {"base/menu": [100001]}
    monkeypatch.setattr(legacy, "REPLAY_SHA256", sha256(c._encode(replay)).hexdigest())
    valid = {
        "source": "BASE",
        "changed_schedules": [],
        "task15": legacy.HISTORICAL,
        "replay": replay,
        "denied": sorted(set.union(*c.FIXED.values())),
    }
    assert c._verified(valid)
    assert not c._verified({**valid, "changed_schedules": ["crates/env/tests/new_gen.rs"]})
    assert not c._verified({**valid, "changed_schedules": None})
    assert not c._verified({k: v for k, v in valid.items() if k != "changed_schedules"})

    public = c._public_audit(valid, None)
    approved = {
        **c.POLICY["approved"],
        "replay_sha256": public["replay_sha256"],
        "public_denied_sha256": c._hash(public["denied"]),
        "development_roles_sha256": c._hash(c.allocate(set(public["denied"]), verified=True)),
        "controls_roles_sha256": c._hash(c.allocate(set(public["denied"]), verified=False)),
    }
    monkeypatch.setitem(c.POLICY, "approved", approved)

    monkeypatch.setattr(legacy, "inventory", lambda base, pin: dict(valid))
    clean = c.prepare(tmp_path / "clean")
    assert clean["roles"]["pilot"] and clean["roles"]["screen1"]

    changed = {**valid, "changed_schedules": ["crates/env/tests/new_gen.rs"]}
    monkeypatch.setattr(legacy, "inventory", lambda base, pin: dict(changed))
    blocked = c.prepare(tmp_path / "blocked")
    assert not blocked["roles"]["pilot"] and not blocked["roles"]["screen1"]
    assert blocked["roles"]["dev"] == list(range(10000, 10050))


def test_inventory_detects_added_and_untracked_generators_under_sources(tmp_path, monkeypatch):
    import subprocess

    repo = tmp_path / "repo"
    rl = repo / "civvis-rl"
    (rl / "crates/env/tests").mkdir(parents=True)
    (rl / "tests/python").mkdir(parents=True)
    (rl / "crates/env/tests/props.rs").write_text("base\n")

    def git(*args, cwd=rl):
        return subprocess.check_output(["git", *args], cwd=cwd)

    git("init", "-q", cwd=repo)
    git("config", "user.email", "test@example.com", cwd=repo)
    git("config", "user.name", "Test", cwd=repo)
    git("add", "civvis-rl/crates/env/tests/props.rs", cwd=repo)
    git("commit", "-q", "-m", "base", cwd=repo)
    base = git("rev-parse", "HEAD").decode().strip()

    monkeypatch.setattr(legacy, "ROOT", rl)
    blobs = {"crates/env/tests/props.rs": git("rev-parse", "HEAD:civvis-rl/crates/env/tests/props.rs").decode().strip()}
    assert legacy._changed_schedules(base, blobs) == []

    # Audited AV2-only test additions stay clean.
    (rl / "tests/python/test_av2_custody.py").write_text("# audited\n")
    assert legacy._changed_schedules(base, blobs) == []

    # Untracked new generator under a watched directory must be detected.
    new_gen = rl / "crates/env/tests/new_seed_gen.rs"
    new_gen.write_text("// new seeded generator\n")
    assert legacy._changed_schedules(base, blobs) == ["crates/env/tests/new_seed_gen.rs"]

    # Committed new generator under a watched directory must also be detected.
    git("add", "crates/env/tests/new_seed_gen.rs")
    git("commit", "-q", "-m", "add generator")
    assert legacy._changed_schedules(base, blobs) == ["crates/env/tests/new_seed_gen.rs"]

    # Modifying a BASE file is detected even if someone tries to list it.
    (rl / "crates/env/tests/props.rs").write_text("changed\n")
    assert legacy._changed_schedules(base, blobs) == [
        "crates/env/tests/new_seed_gen.rs",
        "crates/env/tests/props.rs",
    ]
    (rl / "crates/env/tests/props.rs").write_text("base\n")

    # New unreviewed test file under tests/python must also be detected.
    (rl / "tests/python/test_new_seeded.py").write_text("# unreviewed\n")
    assert legacy._changed_schedules(base, blobs) == [
        "crates/env/tests/new_seed_gen.rs",
        "tests/python/test_new_seeded.py",
    ]


def test_ledger_replay_validates_relinked_plan_and_actual_semantics(tmp_path, roster):
    def write_relinked(name, records):
        root = tmp_path / name
        c.prepare(root, fixture=True)
        ledger = c.Ledger(root, fixture=True)
        path = root / "ledger.jsonl"
        previous = path.read_bytes()
        with path.open("ab") as f:
            for event, case_id, uses in records:
                line = c._encode({
                    "previous": sha256(previous).hexdigest(),
                    "event": event,
                    "id": case_id,
                    "uses": uses,
                }) + b"\n"
                f.write(line)
                previous = line
        return root, ledger

    # Unauthorized seed in a synthetically hash-relinked plan/actual pair.
    bad_seed = [{"role": "dev", "seed": 100001, "kind": "game", "row": None, "episode": None}]
    root, ledger = write_relinked("unauth", [("plan", "case", bad_seed), ("actual", "case", bad_seed)])
    with pytest.raises(ValueError, match="denied"):
        ledger.reconcile()
    with pytest.raises(ValueError, match="denied"):
        c.Ledger(root, fixture=True)

    # Empty uses list in a relinked plan/actual pair.
    root, ledger = write_relinked("empty", [("plan", "case", []), ("actual", "case", [])])
    with pytest.raises(ValueError):
        ledger.reconcile()
    with pytest.raises(ValueError):
        c.Ledger(root, fixture=True)

    # Boolean row accepted by int-like JSON if not strictly validated on replay.
    bool_row = [{"role": "engineering", "seed": 100001, "kind": "explicit", "row": True, "episode": 0}]
    root, ledger = write_relinked("bool-row", [("plan", "case", bool_row), ("actual", "case", bool_row)])
    with pytest.raises(ValueError):
        ledger.reconcile()
    with pytest.raises(ValueError):
        c.Ledger(root, fixture=True)

    # Invalid kind on relinked pair.
    bad_kind = [{"role": "engineering", "seed": 100001, "kind": "bogus", "row": 0, "episode": 0}]
    root, ledger = write_relinked("bad-kind", [("plan", "case", bad_kind), ("actual", "case", bad_kind)])
    with pytest.raises(ValueError):
        ledger.reconcile()
    with pytest.raises(ValueError):
        c.Ledger(root, fixture=True)

    # Forged spent event on a HOLD ledger.
    root, ledger = write_relinked("forged-spent", [("spent", "0" * 64, [])])
    with pytest.raises(ValueError):
        ledger.reconcile()
    with pytest.raises(ValueError):
        c.Ledger(root, fixture=True)
