"""Synthetic V1 feedback. No game or receipt access."""
import pytest

from scripts.av2 import choice_turn
from test_av2_choice_turn import END, RESEARCH, entry, receipt, step
from test_av2_purchase_recheck import PEACE, SCOUT, PLOT, turn


def repeat(arm="stop", *, second=PEACE, status="exact", current=None, extra=False):
    old, steps = turn(arm=arm)
    steps.pop()
    board = steps[-1]["after"]
    action = current or (SCOUT if arm == "stop" else PLOT)
    ledger = old["ledger"][:-1] + [entry(2, 0, second, "prevented"), entry(2, 1, action, status),
                                  entry(2, 2, RESEARCH, "exact" if extra else "cancelled")]
    submitted = status != "cancelled"
    if submitted:
        steps.append(step(2, 1, action, board, board))
    if extra:
        steps.append(step(2, 2, RESEARCH, board, board))
    ledger.append(entry(2, len(ledger), END, "synthetic"))
    steps.append(step(2, len(ledger)-1, END, board, board, synthetic=True))
    return receipt(ledger, steps, turn=57, original_requests=7, plans=2, ai_clones=2, replan_requests=3,
                   replan_decisions=int(submitted)+extra, commits=0, rollbacks=2, synthetic=1,
                   cancelled=old["cancelled"] + 2-int(submitted)-extra, prevented=1,
                   recovered=int(status == "exact"), unusable=int(not submitted), unchanged=int(not submitted))


def validate(pair, **changes):
    args = dict(seat=0, turn=57, variant="V1", after_repeat=True)
    choice_turn.validate(*pair, **dict(args, **changes))


@pytest.mark.parametrize("arm", ["stop", "scout", "full"])
def test_opt_in_can_release_one_order(arm):
    pair = repeat(arm, current=None if arm != "full" else dict(type="improve", unit=7, improvement="farm"))
    cut = None if arm == "stop" else (1, 3)
    validate(pair, after_peace=cut)
    with pytest.raises(ValueError):
        choice_turn.validate(*pair, seat=0, turn=57, variant="V1", after_peace=cut)


@pytest.mark.parametrize("status", ["cancelled", "sighting", "roster_changed"])
def test_negative_and_physical_only_outcomes(status):
    validate(repeat(status=status))


@pytest.mark.parametrize("changes", [dict(after_repeat=1), dict(after_repeat=False), dict(seat=1),
                                     dict(variant="V2"), dict(variant="R1"), dict(after_peace=(1, 3))])
def test_scope(changes):
    with pytest.raises(ValueError):
        validate(repeat(), **changes)


@pytest.mark.parametrize("bad", [dict(extra=True), dict(second=dict(PEACE, player=0)),
                                 dict(current=RESEARCH), dict(second=dict(PEACE, give_gold=1.))])
def test_one_ordinary_order_after_identical_repeat(bad):
    with pytest.raises(ValueError):
        validate(repeat(**bad))


def test_absence_is_not_refusal():
    report, steps = repeat()
    del report["attempts"][3]
    del steps[3]
    report["ledger"][3]["status"] = "unoffered"
    with pytest.raises(ValueError):
        validate((report, steps))


def test_permitted_order_still_needs_a_masked_repeat():
    report, steps = repeat()
    steps[4]["menu"].append(PEACE)
    steps[4]["selection"]["prefix_len"] += 1
    report["attempts"][4]["selection"]["prefix_len"] += 1
    with pytest.raises(ValueError):
        validate((report, steps))


def test_marker_count():
    from scripts.av2 import retry
    text = (retry.TAG + "{}\n") * 6
    assert retry.extract("prefix\n" + text) == text
    for bad in (text + text, text.split("\n", 1)[1], text + "av2_retry stray\n"):
        with pytest.raises(ValueError):
            retry.extract(bad)


def test_frames_preserve_order_targets_and_both_origins():
    from scripts.av2 import retry
    report, steps = repeat()
    for step_, view in zip(steps, "abcdeff"):
        step_["before"]["view"] = view
    frames = [dict(view=view, overflow=False,
                   requests=[dict(action=e["action"], target=None) for e in report["ledger"]
                             if e["plan"] == p and e["status"] != "synthetic"])
              for p, view in [(1, "a"), (2, "e")]]
    run = dict(report=report, steps=steps, frames=frames)
    retry._frames(run)
    for wrong in (dict(overflow=True), dict(view="a"), dict(requests=frames[1]["requests"][:-1])):
        with pytest.raises(ValueError):
            retry._frames(dict(run, frames=[frames[0], dict(frames[1], **wrong)]))
    frames[1]["requests"][-1]["target"] = 0
    with pytest.raises(ValueError):
        retry._frames(run)
