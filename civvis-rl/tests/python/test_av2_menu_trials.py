"""Three full engineering histories for the first newly opened production choice."""
import gzip
from pathlib import Path

from scripts.av2 import causes, interventions as iv, menu_trials


def test_founding_refresh_changes_the_first_order_at_the_same_pending_menu():
    path = Path(__file__).resolve().parents[1] / "fixtures/av2_founding.jsonl.gz"
    archived, revised, peer = [causes.decode(line) for line in gzip.decompress(path.read_bytes()).splitlines()]
    assert [iv.fingerprint(case) for case in (archived, revised, peer)] == [
        "f0dd979fa3efbccf030b9a86b62607f87afd12d5ed5cda4ce40f2abac91ad2c3",
        "49a080aee678ae8d2fba85b3a7aacecc5070cd73d085604414bf037396ad09de",
        "91dbb13961fe6dc59fdc976ea67e1d2141fadd24362dce82f939ca28094c5c17",
    ]
    key = menu_trials.engineering_key(1)
    iv.check_native_path(iv.native_paths()[100123, 1], key, archived["row"]["native"], archived["events"][:7])
    v, r = menu_trials.PLANNERS
    # _trial compares the native control and validates each reported
    # disposition, budget and actual menu choice against the engine trace.
    old, new, reference = [menu_trials._trial(case, 1, name, archived)
                           for case, name in ((archived, v), (revised, v), (peer, r))]
    split = iv.first_split(old, new)
    assert (split["relation"], split["decision"]) == ("different_choice", 5)
    before, after = split["left"], split["right"]
    assert before["before"] == after["before"]
    assert before["menu"] == after["menu"] and len(after["menu"]) == 5
    assert (before["plan"], after["plan"]) == (2, 3)
    assert before["action"] == {"type": "end_turn"}
    scout = {"type": "produce", "city": 5, "item": {"unit": "scout"}}
    assert after["action"] == scout == before["menu"][2]
    assert [e["turn"] for e in old[0] if e["action"] == scout] == [2]
    assert [e["turn"] for e in new[0] if e["action"] == scout] == [1]
    assert new[0][5]["queues"] == [{"field": "5", "before": [], "after": [scout["item"]]}]
    first = new[1][1]
    assert (first["plans"], first["rollbacks"], first["commits"], first["synthetic"]) == (3, 2, 1, 0)
    assert [d for d in first["ledger"] if d["status"] == "production_opened"] == [
        dict(plan=2, offset=2, action=before["action"], status="production_opened")]
    assert iv.first_split(new, reference) == dict(relation="matched_choices", decisions=10)
    assert revised["events"][-1]["after"] == peer["events"][-1]["after"]
    assert archived["events"][-1]["after"]["game"] != revised["events"][-1]["after"]["game"]
    assert archived["row"]["ttm"] == revised["row"]["ttm"] == peer["row"]["ttm"]
