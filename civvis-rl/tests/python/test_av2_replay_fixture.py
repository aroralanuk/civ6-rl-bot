"""The lab's staged movement check cannot establish natural support or training success."""
from copy import deepcopy
import json

import pytest

from scripts.av2 import replay_fixture as replay


def staged():
    return dict(staged_gold=True, gold_before=100000., gold_after=99920., quote=80.,
                leave=dict(type="move",unit=2,to=[17,5]), birth=6,
                deploy=dict(type="move",unit=6,to=[17,4]), origin=[16,5],arrival=[17,4],
                purchase=dict(city=5,type="buy",currency="gold",formation=0,unit="warrior"),
                skipped_purchase_refusal="not your unit")


def test_deploy_geometry_accepts_a_wrapped_exit():
    item = staged()
    item["origin"] = [0,0]
    item["leave"]["to"] = [27,0]
    item["deploy"]["to"] = item["arrival"] = [0,1]
    replay.check_deployment(item)


@pytest.mark.parametrize("path,bad",[
    ("birth",2),("birth",True),("deploy.unit",2),("leave.type","move_to"),("staged_gold",1),
    ("gold_before",80),("gold_after",99920.01),("quote",81),("purchase.formation",False),
    ("purchase.currency","faith"),("purchase.unit","settler"),("arrival",[17,6]),
    ("deploy.to",[16,5]),("skipped_purchase_refusal","no movement points"),
])
def test_stale_actor_wrong_debit_or_false_alternate_fails(path,bad):
    record = staged()
    *keys,field = path.split(".")
    node = record
    for k in keys:
        node = node[k]
    node[field] = bad
    with pytest.raises(ValueError):
        replay.check_deployment(record)


@pytest.mark.parametrize("pos", [[17,5],[16,8],[99,5],[True,6]])
def test_cannot_claim_nonadjacent_or_occupied_arrival(pos):
    record = staged()
    record["deploy"]["to"] = record["arrival"] = pos
    with pytest.raises(ValueError):
        replay.check_deployment(record)


def example():
    start, end, log = "a"*16, "b"*16, "c"*16
    parity = dict(seat=0,turns=3,requests=11,progress=1,game=start,log=log,log_len=23)
    terminal = dict(seat=0,turns=3,summary=dict(verdict=2,turn=4,winner=None),
                    game=end,judge_batches=6,spend=[0,0])
    counts = dict(judge_batches=6,successful_orders=23)
    native = dict(row=dict(native=deepcopy(terminal["summary"]),
                           native_detail=dict(counters=counts,turns=3,spend=[0,0])),
                  events=[dict(arm="N",status="terminal",source="boundary",end_cause="turn_cap",
                    before=dict(game="fnv1a64:"+start,log="fnv1a64:"+log),
                    after=dict(game="fnv1a64:"+end,log="fnv1a64:"+log))])
    return parity, terminal, native


@pytest.mark.parametrize("side,key,bad",[
    (0,"game","c"*16),(0,"seat",False),(0,"progress",20),(0,"log_len",24),(0,"log","f"*16),
    (1,"game","a"*16),(1,"seat",1),(1,"turns",2),(1,"spend",[0,2]),(1,"judge_batches",5),
    (1,"summary",{}),
])
def test_match_both_native_boundaries(side,key,bad):
    arguments = example()
    replay.check_native(*arguments,seat=0)
    arguments[side][key] = bad
    with pytest.raises(ValueError):
        replay.check_native(*arguments,seat=0)


def log_lines():
    def line(tag, value):
        return "av2_replay "+tag+" "+json.dumps(value)
    p,v,_ = example()
    return ["running 1 test",f"test {replay.TEST} ... av2_replay start 100123 fixture",
            line("verdict",v),line("verdict",dict(v,seat=1)),
            line("parity",[p,dict(p,seat=1)]),line("deployment",staged()),"ok",
            "test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 1.01s"]


def test_log_reader_accepts_exactly_one_complete_pair():
    lines = log_lines()
    p,v,d = replay.parse("\n".join(lines))
    assert [x["seat"] for x in p] == [x["seat"] for x in v] == [0,1]
    assert d==staged()
    for changed in [lines[:-1],lines[1:],lines[:2]+lines[3:],lines+[lines[1]],lines[:-2]+lines[2:],
                    [s.replace("100123","100139") for s in lines],
                    [s.replace("0 filtered","3 filtered") for s in lines],
                    [s.replace('"quote":','"quote": 80.0, "quote":') for s in lines]]:
        with pytest.raises(ValueError):
            replay.parse("\n".join(changed))
