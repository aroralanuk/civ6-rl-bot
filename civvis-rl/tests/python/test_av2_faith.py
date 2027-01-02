"""Synthetic local interventions. No campaign or simulator access."""

from copy import deepcopy
import pytest
from scripts.av2 import faith as iv


def stamp(i):
    return {"game": f"fnv1a64:{i:016x}", "log": f"fnv1a64:{i+1:016x}"}


def witness():
    buy = dict(type="buy",city=16,unit="pikeman",formation=0,currency="faith")
    gov = dict(type="government",government="theocracy")
    plain = dict(government="oligarchy",faith=500.,quote=None,paid=0.,error="faith cannot purchase that unit",
                 visible_offer=False,anarchy=0,births=[],before=stamp(1),after=stamp(1),civic=True,tech=True,
                 trainable=True,center=[3,8],queue=None,resource=None,stock=None,remaining_stock=None)
    enabled = dict(plain,government="theocracy",quote=340.,paid=340.,error=None,visible_offer=True,
                   before=stamp(2),after=stamp(3),births=[
                       dict(id=761,owner=1,kind="pikeman",formation=0,pos=[3,8],moves=2.)])
    deployment = dict(actor=761,before=stamp(3),hills=[[3,9],[4,8]],flat=[[2,8]],attempt=dict(
        action=dict(type="move",unit=761,to=[3,9]),initially_empty=True,error=None,position=[3,9],after=stamp(4)))
    deployment["from"] = [3,8]
    return dict(schema="task29.faith/1",seat=1,turn=137,buy=buy,control=plain,enabled=enabled,
                adoption=dict(action=gov,error=None,first=True,visible_offer=True,before=stamp(1),after=stamp(2)),
                deploy=deployment)


def test_same_prefix_local_mechanism_does_not_assume_the_planners_id():
    result = iv.faith_support(witness())
    assert result["enabled"] and result["deployed"] and result["visible_choices"]
    assert result["born"] == 761 and result["promotion"] == "HOLD"


@pytest.mark.parametrize("fault",["repeated","anarchy","missing_tech","unfunded","underpaid","wrong_owner",
                                  "queued","no_permission","wrong_cost","alternate_permission","old_actor",
                                  "no_flat","stopped","refused","unobserved","different_tile","unoffered",
                                  "occupied","queue_changed"])
def test_do_not_credit_the_wrong_or_failed_chain(fault):
    w = witness()
    a, b, m = w["adoption"],w["enabled"],w["deploy"]
    if fault=="repeated":
        a["first"]=False
    if fault=="anarchy":
        b["anarchy"]=2
    if fault=="missing_tech":
        b["tech"]=False
    if fault=="unfunded":
        b["faith"]=12.
    if fault=="underpaid":
        b["paid"]=300.
    if fault=="wrong_owner":
        b["births"][0]["owner"]=0
    if fault=="queued":
        b["births"].append(dict(b["births"][0],id=765))
    if fault=="no_permission":
        b["error"]="faith cannot purchase that unit"
    if fault=="wrong_cost":
        b["quote"]=True
    if fault=="alternate_permission":
        w["control"].update(error=None,paid=320.,quote=320.,visible_offer=True,after=stamp(7))
    if fault=="old_actor":
        m["attempt"]["action"]["unit"]=128
    if fault=="no_flat":
        m["flat"]=[]
    if fault=="stopped":
        m["attempt"]["position"]=[3,8]
    if fault=="occupied":
        m["attempt"]["initially_empty"]=False
    if fault=="queue_changed":
        b["queue"]=dict(type="unit",unit="pikeman")
    if fault=="refused":
        m["attempt"]["error"]="occupied"
    if fault=="unobserved":
        m["hills"]=[]
    if fault=="different_tile":
        m["attempt"]["action"]["to"]=[2,8]
    if fault=="unoffered":
        a["visible_offer"]=False
    result = iv.faith_support(w)
    assert not (result["deployed"] and result["visible_choices"])


@pytest.mark.parametrize("arm",["adoption","enabled","deploy"])
def test_detached_forks_fail_closed(arm):
    w = witness()
    w[arm]["before"] = stamp(97)
    with pytest.raises(ValueError):
        iv.faith_support(w)


def retained():
    def field(name,after,before=None):
        return dict(field=name,before=before,after=after)
    requests = []
    for city, off, birth, tail, target in [(16,16,128,28,[5,9]),(41,31,130,35,[1,7])]:
        data = witness()
        data["buy"]["city"] = city
        projection = dict(projected_government="theocracy",projected_births=[birth],reconstructed=True)
        request = dict(status="request",turn=137,order_offset=off,seat=1,plan=136,before=stamp(1),
                       action=data["buy"],prefix_len=5,index=None,full_rank=None)
        buy = dict(request,resources=[field("faith_probe",data,projection),
                   field("clone_apply",dict(real=dict(error=iv.REFUSAL)))])
        attack = dict(request,order_offset=tail,action=dict(type="attack",unit=birth,target=target),
                      resources=[],units=[field("actor",None)])
        requests.extend([buy,attack])
    return requests


def test_preserve_both_same_turn_interventions_without_assuming_cross_fork_ids():
    events = retained()
    # A blocked buy on the second actual prefix is a valid negative observation.
    probe = events[2]["resources"][0]["after"]
    probe["enabled"].update(error="cannot afford",paid=0.,births=[],after=stamp(2))
    probe["deploy"] = None
    results = iv.local_trials(events)
    assert [r["result"]["enabled"] for r in results] == [True,False]
    assert [r["projected_birth"] for r in results] == [128,130]
    assert results[0]["result"]["born"] == 761


@pytest.mark.parametrize("fault", ["drop","duplicate","target","turn","city","actor","branch","origin","offer","id"])
def test_live_trial_must_match_actual_request_and_followup(fault):
    events = retained()
    if fault=="drop":
        events.pop()
    if fault=="duplicate":
        events.append(deepcopy(events[0]))
    if fault=="target":
        events[3]["action"]["target"]=[1,6]
    if fault=="turn":
        events[1]["turn"]=138
    if fault=="city":
        events[0]["action"]["city"]=41
    if fault=="actor":
        events[1]["units"][0]["before"]={"owner":1}
    if fault=="branch":
        events[1]["plan"]=135
    if fault=="origin":
        events[2]["before"]=stamp(9)
    if fault=="offer":
        events[0]["full_rank"]=1
    if fault=="id":
        events[2]["resources"][0]["before"]["projected_births"]=[128]
    with pytest.raises(ValueError):
        iv.local_trials(events)


def test_faith_report_rechecks_the_frozen_endpoint_and_never_promotes(tmp_path, monkeypatch, capsys):
    import json
    import sys
    from scripts.av2 import interventions

    slot = (10028, 1, "fog")
    frozen = iv.causes.historical_m()[slot]
    melee = frozen["melee"]
    key = next(k for k in iv.causes.keys() if iv.causes.case(k) == slot)
    end = dict(status="terminal", after=frozen["M"].copy())
    chain = dict(key=key, arm="M", run_sha256="a" * 64, events=retained() + [end],
                 coverage={k:dict(attack=melee[k]) for k in ("requested","covered")},
                 counters={"attack.historical_missing":melee["unit_missing"],"attack.missed":melee["missed"]})

    def checked(root, witness):
        assert root == tmp_path and witness == slot
        return chain

    monkeypatch.setattr(iv.causes, "report", checked)
    monkeypatch.setattr(sys, "argv", ["interventions", "--faith", "--root", str(tmp_path)])
    interventions.main()
    report = json.loads(capsys.readouterr().out)
    assert report["key"] == key and report["supported"] == 2
    assert report["promotion"] == report["confirmation"] == "HOLD"
    assert report["trace_sha256"] == iv.baseline.TRACE_EVENTS_SHA
    assert report["run_sha256"] == chain["run_sha256"]
    end["after"].update(game=stamp(2)["game"])
    with pytest.raises(ValueError, match="historical terminal"):
        interventions.main()
    assert not capsys.readouterr().out


@pytest.mark.parametrize("stage", ["adoption", "enabled", "deploy"])
@pytest.mark.parametrize("unchanged", ["game","log"])
def test_realized_actions_require_both_state_and_log_change(stage,unchanged):
    w = witness()
    snapshot = w[stage]
    end = (snapshot["attempt"] if stage=="deploy" else snapshot)["after"]
    end[unchanged] = snapshot["before"][unchanged]
    if stage == "adoption":
        w["enabled"]["before"] = end
    if stage == "enabled":
        w["deploy"]["before"] = end
    assert not iv.faith_support(w)["deployed"]


def fixture_log(tmp_path, fault=None):
    import json

    positive = dict(witness(), seat=0, turn=1)
    positive["enabled"]["births"][0]["owner"] = 0
    repeat, poor = deepcopy(positive), deepcopy(positive)
    for negative in repeat, poor:
        negative.update(deploy=None)
        negative["enabled"].update(error=iv.REFUSAL, government=None, births=[], quote=None, paid=0.,
                                   after=stamp(2), visible_offer=False, anarchy=3)
    repeat["adoption"]["first"] = False
    poor["control"]["faith"] = 0.
    poor["enabled"].update(faith=0., quote=340., error="cannot afford", government="theocracy",anarchy=0)
    if fault=="scope":
        positive.update(seat=1, turn=137)
    if fault=="arrival":
        positive["deploy"]["attempt"]["position"] = [3,8]
    if fault=="controls":
        repeat, poor = poor, repeat
    if fault=="different_city":
        repeat["buy"]["city"] = 17
    if fault=="repeat_failed":
        repeat["control"]["anarchy"] = 3
        repeat["adoption"].update(before=stamp(1),after=stamp(1),error="in anarchy")
        repeat["enabled"].update(before=stamp(1),after=stamp(1))
    if fault=="already_anarchy":
        repeat["control"]["anarchy"] = 1
    if fault=="wrong_government":
        repeat["control"]["government"] = "autocracy"
    if fault=="lost_funding":
        poor["control"]["faith"] = positive["control"]["faith"]
    if fault=="extra_funding":
        repeat["control"]["faith"] = 0.
    if fault=="repeat_no_tech":
        repeat["enabled"]["tech"] = False
    if fault=="repeat_no_civic":
        repeat["control"]["civic"] = False
    if fault=="repeat_wrong_refusal":
        repeat["enabled"]["error"] = "cannot afford"
    if fault=="unfunded_changed_quote":
        poor["enabled"]["quote"] += 1.
    if fault=="unfunded_moved_center":
        poor["enabled"]["center"] = [3,7]
    if fault=="repeat_unchanged_log":
        repeat["adoption"]["after"]["log"] = repeat["adoption"]["before"]["log"]
        repeat["enabled"].update(before=stamp(2),after=stamp(2))
        for side in ("before","after"):
            repeat["enabled"][side]["log"] = repeat["adoption"]["after"]["log"]
    message = "av2_faith fixture " + json.dumps([positive, repeat, poor]) + "\n"
    d = tmp_path / "tests"
    d.mkdir()
    log = d / "av2_executor.log"
    log.write_text("av2_executor start 100123 fixture\n" + message * (2 if fault=="duplicate" else 1))
    receipt = dict(log_sha256=iv.causes.sha(log), exit=1 if fault=="failed" else 0)
    (d / "av2_executor-actual.json").write_text(json.dumps(receipt))
    if fault=="modified":
        log.write_text(log.read_text() + "\n")
    return positive


def test_rust_fixture_exercises_same_reader_without_entering_development(tmp_path, monkeypatch, capsys):
    import json
    import sys
    from scripts.av2 import interventions

    staged = fixture_log(tmp_path)
    monkeypatch.setattr(sys, "argv", ["interventions", "--faith-fixture", "--root", str(tmp_path)])
    interventions.main()
    report = json.loads(capsys.readouterr().out)
    assert report["scope"] == "engineering" and report["promotion"] == "HOLD"
    assert report["positive"]["deployed"] and report["positive"]["visible_choices"]
    assert not report["repeat"]["enabled"] and not report["unfunded"]["enabled"]
    with pytest.raises(ValueError):
        iv.faith_support(staged)


@pytest.mark.parametrize("fault", ["scope","arrival","controls","different_city","duplicate","failed","modified",
    "repeat_failed","already_anarchy","wrong_government","lost_funding","extra_funding","repeat_no_tech",
    "repeat_no_civic","repeat_wrong_refusal","unfunded_changed_quote","unfunded_moved_center","repeat_unchanged_log"])
def test_fixture_needs_a_single_positive_and_two_matched_negatives(tmp_path, fault):
    fixture_log(tmp_path, fault)
    with pytest.raises(ValueError):
        iv.engineering_fixture(tmp_path)


@pytest.mark.parametrize("group,bad", [
    ("hills",[3,11]), ("flat",[3,11]), ("hills",[4,9]), ("flat",[2,7]),
    ("hills",[30,8]), ("flat",[-24,8]),
])
def test_each_objective_must_be_a_canonical_micro_duel_neighbor(group, bad):
    w = witness()
    trial = w["deploy"]
    trial[group] = [bad]
    if group == "hills":
        trial["attempt"]["action"]["to"] = bad
        trial["attempt"]["position"] = bad
    with pytest.raises(ValueError, match="objective"):
        iv.faith_support(w)


@pytest.mark.parametrize("origin,objective,flat", [
    ([-4,8],[23,8],[-3,8]), ([23,8],[-4,8],[22,8]),
    ([3,8],[4,7],[2,9]), ([3,8],[3,7],[3,9]),
])
def test_wire_positions_use_wrapped_axial_coordinates(origin, objective, flat):
    w = witness()
    w["control"]["center"] = w["enabled"]["center"] = origin
    w["enabled"]["births"][0]["pos"] = origin
    trial = w["deploy"]
    trial.update(hills=[objective], flat=[flat])
    trial["from"] = origin
    trial["attempt"]["action"]["to"] = trial["attempt"]["position"] = objective
    assert iv.faith_support(w)["deployed"]


def continuations():
    for faith, legacy, recovered in [
        ("Offered", 4, 4), ("Omitted", 2, 4), ("Refused", 3, 5),
    ]:
        movement = "applied" if faith == "Offered" else "unoffered"
        for gold in ("false", "true"):
            common = f"{faith} gold={gold}"
            success = "true" if faith == "Offered" else "false"
            yield f"av2_faith_continuation {common} extra=0 decisions={legacy} recovered=0 deployed={success}"
            if gold == "true" and faith != "Offered":
                yield f"av2_faith_continuation {common} extra=1 decisions={recovered} recovered=1 deployed=true"
            else:
                yield f"av2_faith_continuation {common} extra=1 decisions={legacy} recovered=0 deployed={success}"
            yield f"av2_faith_legacy {common} decisions={legacy} movement={movement} deployed={success}"


def test_recovery_requires_three_matching_arms_per_cell(tmp_path, monkeypatch, capsys):
    import json
    import sys
    from scripts.av2 import interventions

    fixture_log(tmp_path)
    # The archived three-way adoption probe alone remains valid as that
    # diagnostic but cannot establish a matched continuation.
    with pytest.raises(ValueError, match="continuation"):
        iv.engineering_fixture(tmp_path, continuations=True)
    log = tmp_path / "tests/av2_executor.log"
    log.write_text("\n".join(continuations()) + "\n" + log.read_text())
    (tmp_path / "tests/av2_executor-actual.json").write_text(json.dumps(
        dict(log_sha256=iv.causes.sha(log), exit=0)))
    monkeypatch.setattr(sys, "argv", ["interventions", "--faith-continuations", "--root", str(tmp_path)])
    interventions.main()
    report = json.loads(capsys.readouterr().out)
    assert report["scope"] == "engineering" and report["promotion"] == "HOLD"
    rows = report["continuations"]
    assert len(rows) == 6
    assert [(r["faith"], r["gold"]) for r in rows if r["recovered"]] == [
        ("Omitted", True), ("Refused", True)]
    assert [r["decisions"] for r in rows][-1] == {"L": 3, "V0": 3, "V1": 5}


@pytest.mark.parametrize("old,new", [
    ("Omitted gold=false", "Omitted gold=true"),
    ("extra=0", "extra=1"),
    ("decisions=5", "decisions=4"),
    ("decisions=2", "decisions=3"),
    ("movement=unoffered", "movement=applied"),
    ("deployed=false", "deployed=true"),
    ("recovered=1", "recovered=0"),
    ("gold=true", "gold=1"),
    ("av2_faith_legacy", "unknown_arm"),
])
def test_changed_recovery_witness_is_not_a_paired_control(old, new):
    text = "\n".join(continuations())
    assert old in text
    with pytest.raises(ValueError, match="continuation"):
        iv.check_continuations(text.replace(old, new, 1))


def test_unexpected_or_extra_continuation_is_rejected():
    rows = list(continuations())
    with pytest.raises(ValueError, match="continuation"):
        iv.check_continuations("\n".join(rows + rows[-1:]))
