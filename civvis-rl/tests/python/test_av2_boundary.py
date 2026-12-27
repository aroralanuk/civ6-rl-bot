"""No constructors. Bind both reconstructions to the exact same archived batch."""
from copy import deepcopy

import pytest

from scripts.av2 import boundary as b


def evidence(actions=None):
    key = dict(seed=10003, seat=1, study="C", fog_honest=False, opp="Basic", free_cities="Basic",
               replicate=0, max_turns=250, opponent_seed_salt=0)
    if actions is None:
        actions = [[1, {"type":"end_turn"}]]
    base = dict(log_len=10+len(actions), game="fnv1a64:"+"1"*16, log="fnv1a64:"+"2"*16,
                notes="3"*64, fog_memory="4"*64, visible="5"*64, without_notes="6"*64)
    pre = dict(base, log_len=10, log="fnv1a64:"+"0"*16)
    base["log"] = b.log_after(pre["log"],actions)
    scalar = dict(base, notes="7"*64, visible="8"*64, without_notes="9"*64, fog_memory="a"*64)
    target = dict(key=key, turn=36, native=base, scalar=scalar, terminal=dict(base, log_len=80),
                  start=10, orders=len(actions), decision=6+len(actions)-1, fallback=False,
                  arms=["E+-exact","E+-expanded"])
    out = dict(key=key, turn=36, native=base, terminal=dict(base, log_len=80), before=pre, prefix=pre,
               rolling=scalar, immediate=scalar, deferred=base, actions=actions,
               fallback=False, native_only=[], native_only_memory=[],
               action_sha256=b.causes.digest(actions), previous_differences=0,
               memory=[dict(seat=0,field="remembered_tiles")], gameplay=[])
    return target, {k:deepcopy(v) for k,v in out.items()}


def test_deferred_observation_requires_paired_evidence():
    target, out = evidence()
    assert b.compare(target,out) == "deferred_visibility"
    out["immediate"]["notes"] = "b"*64
    out["immediate"]["visible"] = "c"*64
    assert b.compare(target,out) == "deferred_visibility"


@pytest.mark.parametrize("field", ["before", "prefix", "immediate", "deferred", "rolling", "native", "terminal"])
@pytest.mark.parametrize("key", ["game", "fog_memory", "log", "without_notes"])
def test_any_material_change_keeps_blocker(field,key):
    target, out = evidence()
    out[field] = dict(out[field], **{key:"fnv1a64:"+"e"*16 if key in ("game","log") else "e"*64})
    assert b.compare(target,out) == "unexplained"


@pytest.mark.parametrize("failure", ["seat","orders","digest","prior","log_len","memory","gameplay","turn"])
def test_no_substitution_of_case_order_or_actual_cause(failure):
    target, out = evidence()
    if failure == "seat":
        out["key"]["seat"] = 0
    if failure == "orders":
        out["actions"][0][0] = 0
    if failure == "digest":
        out["action_sha256"] = "a"*64
    if failure == "prior":
        out["previous_differences"] = 1
    if failure == "log_len":
        out["before"]["log_len"] += 1
    if failure == "memory":
        out["memory"] = []
    if failure == "gameplay":
        out["gameplay"] = ["/players/0/x"]
    if failure == "turn":
        out["turn"] = 35
    assert b.compare(target,out) == "unexplained"


def test_a_gameplay_difference_needs_an_actual_field_witness():
    target, out = evidence()
    target["scalar"]["game"] = "fnv1a64:"+"a"*16
    for arm in ("rolling", "immediate"):
        out[arm]["game"] = target["scalar"]["game"]
    assert b.compare(target,out) == "unexplained"
    out["gameplay"] = ["/players/0/x"]
    assert b.compare(target,out) == "deferred_visibility_and_gameplay"


@pytest.mark.parametrize("paths", [
    ["/players/1/explored"] * 2, ["/"], ["//"], ["/players/1/"], ["/players//explored"],
    ["/players/3/explored"], ["/players/01/explored"], ["/players/1"], ["/players/1/x~2"],
    ["/players/1/remembered_tiles"], ["/players/0/remembered_cities/0"],
    ["/players/0/turn_units"], ["/players/2/turn_visible/4"], ["/players/1/explored", []],
    ["/fog_memory"], ["/players/1/fog_memory"],
])
def test_invalid_or_memory_only_paths_cannot_witness_gameplay(paths):
    target, out = evidence()
    target["scalar"]["game"] = "fnv1a64:"+"a"*16
    for arm in ("rolling", "immediate"):
        out[arm]["game"] = target["scalar"]["game"]
    out["gameplay"] = paths
    assert b.compare(target, out) == "unexplained"


def test_gameplay_paths_allow_escaped_field_names_and_non_player_changes():
    assert b.gameplay_paths(["/players/1/counters/a~1b~0c", "/turn"])


def test_action_bytes_are_bound_to_the_log_even_with_new_digest():
    target, out = evidence()
    out["actions"][0][1] = {"type":"produce", "city":1, "item":{"unit":"warrior"}}
    out["action_sha256"] = b.causes.digest(out["actions"])
    assert b.compare(target, out) == "unexplained"


def test_matching_suffix_cannot_move_both_prefixes_inside_the_archived_batch():
    target, out = evidence([[1, {"type":"fortify", "unit":3}], [1, {"type":"end_turn"}]])
    assert b.compare(target, out) == "deferred_visibility"
    moved = out["actions"].pop(0)
    for field in ("before", "prefix"):
        out[field]["log"] = b.log_after(out[field]["log"], [moved])
        out[field]["log_len"] += 1
    out["action_sha256"] = b.causes.digest(out["actions"])
    assert b.log_after(out["before"]["log"], out["actions"]) == target["native"]["log"]
    assert b.compare(target, out) == "unexplained"


def test_logged_end_cannot_be_relabelled_as_an_out_of_batch_fallback():
    target, out = evidence([[1, {"type":"fortify", "unit":3}], [1, {"type":"end_turn"}]])
    end = out["actions"].pop()
    out["action_sha256"] = b.causes.digest(out["actions"])
    out["fallback"] = True
    assert b.log_after(out["before"]["log"], out["actions"] + [end]) == target["native"]["log"]
    assert b.compare(target, out) == "unexplained"


@pytest.mark.parametrize("field,value", [("start", 9), ("orders", 2), ("fallback", True)])
def test_archived_batch_constraints_are_independent_of_the_proof(field, value):
    target, out = evidence()
    target[field] = value
    assert b.compare(target, out) == "unexplained"


def test_fallback_log_end_must_be_outside_the_deferred_batch():
    target, out = evidence()
    target["fallback"] = True
    out["actions"] = [[1, {"type":"fortify", "unit":3}]]
    out["action_sha256"] = b.causes.digest(out["actions"])
    h = b.log_after(out["before"]["log"], out["actions"] + [[1, {"type":"end_turn"}]])
    for record in (target["native"], target["scalar"], out["native"], out["rolling"],
                   out["immediate"], out["deferred"]):
        record.update(log_len=12, log=h)
    assert b.compare(target, out) == "unexplained"
    out["fallback"] = True
    assert b.compare(target, out) == "deferred_visibility"


@pytest.mark.parametrize("field", ["native_only","native_only_memory"])
def test_unlogged_native_write_cannot_be_explained_by_flush(field):
    target, out = evidence()
    out[field] = ["/players/0/city_directives"]
    assert b.compare(target,out) == "unexplained"


def test_constructor_evidence_requires_exactly_one_marker_for_that_key():
    target, _ = evidence()
    start = b"av2_boundary start 10003 1 36\n"
    assert b.marker(start, target)
    for invalid in (b"", start*2, start[:-1], start.replace(b"1 36", b"0 36"),
                    start.replace(b"36",b"37"), start.replace(b"10003",b"10004")):
        assert not b.marker(invalid,target)


def test_reject_replaced_reference_before_loading_games(tmp_path):
    path = tmp_path / "first.jsonl"
    path.write_text("{}\n")
    with pytest.raises(ValueError, match="archived Task 26"):
        b.targets(path)


def test_order_wire_preserves_serde_struct_order_and_rejects_shadow_fields(tmp_path):
    path = tmp_path / "proof.json"
    actions = [[1, {"type":"attack", "unit":4, "to":[1,2]}]]
    wire = b.compact(actions).decode()
    path.write_bytes(b.compact({"wire":wire}))
    assert b.compact(b.proof(path)["actions"]).decode() == wire
    reordered = [[1, {"unit":4, "type":"attack", "to":[1,2]}]]
    prev = "fnv1a64:0000000000000000"
    assert b.log_after(prev, actions) != b.log_after(prev, reordered)
    for item in ({"wire":wire, "actions":[]}, {"wire":'[[1,{"type":"a","type":"b"}]]'},
                 {"wire":wire+" "}):
        path.write_bytes(b.compact(item))
        with pytest.raises(ValueError):
            b.proof(path)


def separate_breaks():
    proposed = {"type":"fortify", "unit":17}
    actual = {"type":"end_turn"}
    key = {"seat":1}
    row = dict(variant="E+-exact", key=key, ttm_detail=dict(counters={"aligned_orders":44}))
    def change(name, a, b):
        return dict(field=name, before=a, after=b)
    left = dict(log_len=11, log="identical")
    matched = dict(status="first_board_difference", turn=5, seat=1, sequence=0,
                   source="boundary", origin="observed", resources=[change("state",left,dict(left))])
    probe = dict(error=None, plus_rank=None, movement=None)
    gap = dict(status="unlisted", turn=8, seat=1, sequence=1, source="proposal",
               origin="reconstructed", action=proposed, resources=[
                   change("prefix",dict(aligned=44, next=[1, proposed]), dict(log_len=44)),
                   change("clone_apply", None, dict(real=probe,view=probe))])
    mismatch = dict(status="first_log_difference", turn=8, seat=1, sequence=2, action=actual,
                    source="learner_attempt", origin="observed", resources=[
                        change("common_prefix",44,44), change("log_entry",[1,proposed],[1,actual])])
    end = dict(status="terminal", resources=[change("state",{}, {})])
    return row, [matched, gap, mismatch, end]


def test_later_missing_order_cannot_discharge_an_earlier_board_difference():
    row, events = separate_breaks()
    before = b.compact(events)
    assert b.subsequent_split(row,events) == dict(
        turn=8, prefix=44, kind="fortify", mechanism="executable_unlisted", gap=1, split=2)
    assert b.causes.reference_break(row, events) == ("unknown_boundary", True)
    assert b.causes.break_witness(row, events) is events[0]
    assert b.compact(events) == before


def batch_event():
    pair, (event, *_) = separate_breaks()
    pair["native_detail"] = dict(id="N", counters=dict(ai_fallbacks=0))
    pair["ttm_detail"]["counters"]["refusal"] = 1
    pair["coverage"] = dict(decisions=30, refusals=[[8, {"type":"trade"}]])
    event.update(order_offset=2, decision=7)
    return pair, event


def test_archived_batch_uses_last_zero_based_offset_and_allows_later_refusals():
    pair, event = batch_event()
    assert b.archived_batch(pair, event) == dict(start=8, orders=3, decision=7, fallback=False)


@pytest.mark.parametrize("field,value", [
    ("decision", 1), ("decision", 11), ("decision", False), ("order_offset", -1),
    ("order_offset", True), ("refusal_turn", 5), ("refusal_turn", 4), ("decisions", 7),
    ("ai_fallbacks", 1), ("ai_fallbacks", False), ("dead_seat_ends", 1), ("refusal", 0),
])
def test_unsupported_attempt_counts_or_fallback_evidence_cannot_define_a_batch(field, value):
    pair, event = batch_event()
    if field == "refusal_turn":
        pair["coverage"]["refusals"][0][0] = value
    elif field == "decisions":
        pair["coverage"][field] = value
    elif field == "ai_fallbacks":
        pair["native_detail"]["counters"][field] = value
    elif field in ("dead_seat_ends", "refusal"):
        pair["ttm_detail"]["counters"][field] = value
    else:
        event[field] = value
    with pytest.raises(ValueError):
        b.archived_batch(pair, event)


@pytest.mark.parametrize("mutation", [
    "earlier", "next", "prefix", "same", "actor", "action", "order", "origin", "log", "missing",
    "duplicate", "present"
])
def test_unrelated_or_unverified_downstream_omission_cannot_be_used(mutation):
    row, ev = separate_breaks()
    batch, gap, split, _ = ev
    if mutation == "earlier":
        gap["turn"] = 4
    if mutation == "next":
        gap["resources"][0]["before"]["next"] = [1, {"type":"produce"}]
    if mutation == "prefix":
        gap["resources"][0]["before"]["aligned"] = 43
    if mutation == "same":
        split["resources"][1]["after"] = split["resources"][1]["before"]
    if mutation == "actor":
        gap["seat"] = 0
    if mutation == "action":
        split["action"] = {"type":"produce"}
    if mutation == "order":
        gap["sequence"] = 2
    if mutation == "origin":
        split["origin"] = "reconstructed"
    if mutation == "log":
        batch["resources"][0]["after"]["log"] = "other"
    if mutation == "missing":
        ev.remove(split)
    if mutation == "duplicate":
        ev.insert(1,deepcopy(batch))
    if mutation == "present":
        gap["resources"][1]["after"]["real"]["plus_rank"] = 9
    with pytest.raises(ValueError):
        b.subsequent_split(row,ev)


def release_identity():
    commit, binary = "b"*40, "c"*64
    source = dict(head=commit, cargo_lock="d"*64, simulator_lock="e"*64)
    stamp = dict(repo_commit=commit, clean=True, civvis_commit=b.custody.PIN, submodule_clean=True,
                 cargo_lock_sha256=source["cargo_lock"], civvis_lock_sha256=source["simulator_lock"],
                 binary_sha256=binary, scripts_config_sha256="f"*64, profile="release", rustflags="",
                 features=b.causes.FEATURES, rustc="rustc 1.97.1", platform="aarch64-apple-darwin",
                 rules_fingerprint="fnv1a64:193d6179c1b5efb3")
    return stamp, source, binary


@pytest.mark.parametrize("field,bad", [
    ("repo_commit","1"*40), ("clean",False), ("submodule_clean",False), ("profile","debug"),
    ("binary_sha256","a"*64), ("civvis_commit","0"*40), ("cargo_lock_sha256","7"*64),
    ("civvis_lock_sha256","d"*64), ("features", []), ("rustflags","-Cdebug-assertions"),
    ("rules_fingerprint","fnv1a64:0000000000000000"), ("scripts_config_sha256",""), ("platform",""),
])
def test_require_matching_lab_binary_before_any_reservation(field,bad):
    stamp, source, binary = release_identity()
    b.check_stamp(stamp,source,binary)
    with pytest.raises(ValueError):
        b.check_stamp(dict(stamp, **{field:bad}), source,binary)


@pytest.mark.parametrize("replace_receipt", [False, True])
def test_closed_archive_rejects_self_consistent_unreviewed_build_and_locks(
        tmp_path, monkeypatch, replace_receipt):
    # Isolate the provenance check with an empty synthetic roster and no starts.
    monkeypatch.setattr(b.baseline, "campaign", lambda root: None)
    monkeypatch.setattr(b, "SCHEDULE", b.causes.digest([]))
    (tmp_path / "split.json").write_bytes(b"{}")
    monkeypatch.setattr(b, "SPLIT", b.sha(tmp_path / "split.json"))
    (tmp_path / "batches.json").write_bytes(b"[]")
    (tmp_path / "ledger.jsonl").write_bytes(b"{}\n")
    (tmp_path / "cargo.jsonl").write_bytes(b"{}\n")
    stamp, source, binary = release_identity()
    source.update(dirty="", simulator_dirty="", simulator=b.custody.PIN,
                  pin=b.custody.PIN, gitlink=b.custody.PIN)
    build = dict(source=source, commit=source["head"], binary=binary, stamp=stamp,
                 argv=b.BUILD, cargo_log=b.sha(tmp_path / "cargo.jsonl"))
    b.baseline.write_json(tmp_path / "build.json", build)
    frozen = b.causes.ROOT / "results/action_v2/visibility-457ab36d6c73/report.json"
    assert b.sha(frozen) == b.REPORT
    candidate = b._report(tmp_path, [])
    receipt = candidate if replace_receipt else b.read(frozen)
    b.baseline.write_json(tmp_path / "report.json", receipt)
    with pytest.raises(ValueError, match="report" if replace_receipt else "build"):
        b.verify(tmp_path, [])


def _joined_case():
    arm = "E+-exact"
    before = dict(arm=arm, turn=25, seat=1, status="first_board_difference", sequence=1,
                  decision=165, order_offset=10)
    split = dict(arm=arm, turn=28, seat=1, status="first_log_difference", sequence=3)
    entry = dict(blocking=True, mechanism="unknown_boundary", first=before, first_log=split,
                 log_equal=False, aligned_orders=362)
    later = dict(turn=28, split=3, gap=2, prefix=362, kind="trade", mechanism="executable_unlisted")
    proof = dict(seed=10007, seat=1, turn=25, arms=[arm], proof="a"*64, later={arm:later},
                 orders=11, fallback=False,
                 reason="deferred_visibility_and_gameplay", gameplay=["/players/1/explored"])
    return entry, proof


def test_visibility_proof_preserves_both_breaks_and_original_observation():
    entry, proof = _joined_case()
    original = deepcopy(entry)
    linked = b.link_proof(entry, proof, "E+-exact", decision=165)
    assert entry == original
    assert linked["first"] == original["first"]
    assert linked["first_log"] == original["first_log"]
    assert linked["mechanism"] == proof["reason"] and linked["blocking"] is False
    assert linked["visibility"]["proof"] == proof["proof"]
    assert linked["visibility"]["later"] == proof["later"]["E+-exact"]


@pytest.mark.parametrize("path,value", [
    (("blocking",),False), (("mechanism",),"N_U_drift"), (("mechanism",),"unknown_success_prefix"),
    (("first","status"),"first_log_difference"), (("first","arm"),"E0"), (("first","turn"),26),
    (("first","order_offset"),9), (("first","decision"),9), (("first","decision"),166),
    (("first","seat"),0), (("first_log","turn"),29), (("first_log","seat"),0),
    (("first_log","sequence"),5), (("first_log","arm"),"F+-expanded"),
    (("first_log","status"),"terminal"), (("aligned_orders",),361), (("log_equal",),True),
])
def test_visibility_proof_cannot_excuse_a_different_failure(path, value):
    entry, proof = _joined_case()
    data = entry
    for key in path[:-1]:
        data = data[key]
    data[path[-1]] = value
    with pytest.raises(ValueError):
        b.link_proof(entry, proof, "E+-exact", decision=165)


@pytest.mark.parametrize("field,value", [
    ("reason","unexplained"), ("reason","deferred_visibility"),
    ("arms",["E0"]), ("arms",["F+-exact"]), ("gameplay",[]),
    ("orders",10), ("fallback",True), ("gameplay",["/players/1/turn_visible"]),
])
def test_unexplained_or_relabelled_batch_still_blocks(field, value):
    entry, proof = _joined_case()
    proof[field] = value
    with pytest.raises(ValueError):
        b.link_proof(entry, proof, "E+-exact", decision=165)


def test_swapped_arm_cannot_clear_an_e0_or_unsupplemented_break():
    for arm in ("E0","E-exact","F-expanded"):
        entry, proof = _joined_case()
        proof["arms"] = [arm]
        proof["later"][arm] = proof["later"].pop("E+-exact")
        entry["first"]["arm"] = entry["first_log"]["arm"] = arm
        with pytest.raises(ValueError):
            b.link_proof(entry, proof, arm, decision=165)


@pytest.mark.parametrize("report", [b"{}", b'{"batches":{"deferred_visibility":26}}'])
def test_missing_or_synthetic_replay_cannot_change_the_receipt(tmp_path, report):
    folder = tmp_path / "visibility"
    folder.mkdir()
    (folder / "report.json").write_bytes(report)
    with pytest.raises(ValueError,match="report"):
        b.attach(tmp_path, {}, {}, {})
