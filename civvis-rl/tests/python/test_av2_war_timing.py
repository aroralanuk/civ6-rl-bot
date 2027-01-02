"""Synthetic passive decisions only. The named checkpoints use invented war starts."""
from copy import deepcopy

import pytest

from scripts.av2.war_timing import classify


def observation(turn, war=False, count=0):
    return dict(turn=turn, view=f"{turn:064x}", alive=[True, True], at_war=war,
                received_dow=count, minimum=8)


def unbounded(turn, status="unknown"):
    return dict(turn=turn, earliest=None, latest=None, age_min=None, age_max=None,
                status=status, corroborated=False)


@pytest.mark.parametrize("first,start,age,status", [(47, 46, 8, "elapsed"), (48, 47, 7, "young")])
def test_100139_seat_zero_t54_rival_acts_before_wrap(first, start, age, status):
    history = [observation(first - 1, count=2)]
    history.extend(observation(t, True, 3) for t in range(first, 55))
    rows = classify(0, history)
    assert rows[0] == unbounded(first - 1, "peace")
    assert rows[1] == dict(turn=first, earliest=start, latest=start, age_min=1, age_max=1,
                           status="young", corroborated=True)
    assert rows[-1] == dict(turn=54, earliest=start, latest=start, age_min=age, age_max=age,
                            status=status, corroborated=True)


@pytest.mark.parametrize("first,age51,age56,status56", [(48, 3, 8, "elapsed"), (49, 2, 7, "young")])
def test_100123_seat_one_t51_and_t56_rival_acts_after_wrap(first, age51, age56, status56):
    history = [observation(first - 1)] + [observation(t, True, 1) for t in range(first, 57)]
    rows = classify(1, history)
    for turn, age, status in [(first, 0, "young"), (51, age51, "young"), (56, age56, status56)]:
        assert rows[turn - first + 1] == dict(turn=turn, earliest=first, latest=first,
                                              age_min=age, age_max=age, status=status, corroborated=True)


@pytest.mark.parametrize("seat", [0, 1])
def test_no_counter_change_leaves_both_possible_starts(seat):
    history = [observation(46)] + [observation(t, True) for t in range(47, 56)]
    rows = classify(seat, history)
    for turn, low, high, status in [(47, 0, 1, "young"), (53, 6, 7, "young"),
                                    (54, 7, 8, "unknown"), (55, 8, 9, "elapsed")]:
        assert rows[turn - 46] == dict(turn=turn, earliest=46, latest=47, age_min=low, age_max=high,
                                       status=status, corroborated=False)


@pytest.mark.parametrize("interruption", [
    observation(14, True, 2),  # skipped turn
    observation(13, True, 3),  # another declaration without an observed peace
    observation(13, True, 1), observation(13, True, 4),
    dict(observation(13, True, 2), alive=[True, False]),
    dict(observation(13, False, 2), alive=[False, True]),
])
def test_broken_continuity_needs_fresh_peace(interruption):
    turn, count = interruption["turn"], interruption["received_dow"]
    history = [observation(11, count=1), observation(12, True, 2), interruption,
               observation(turn + 1, True, count), observation(turn + 2, False, count),
               observation(turn + 3, True, count)]
    rows = classify(0, history)
    assert rows[1]["corroborated"] is True
    assert rows[2:5] == [unbounded(turn), unbounded(turn + 1), unbounded(turn + 2, "peace")]
    assert rows[5] == dict(turn=turn + 3, earliest=turn + 2, latest=turn + 3,
                           age_min=0, age_max=1, status="young", corroborated=False)


@pytest.mark.parametrize("prefix", [
    [], [observation(10, count=3)], [observation(10, count=4)],
    [observation(11, count=2)], [observation(11, count=5)],
    [dict(observation(11, count=3), alive=[False, True])],
])
def test_no_reliable_peace_to_war_transition(prefix):
    rows = classify(1, prefix + [observation(12, True, 4), observation(13, True, 4)])
    assert rows[-2:] == [unbounded(12), unbounded(13)]


def test_outputs_are_independent_and_depend_only_on_the_prefix():
    history = [observation(1), observation(2, True, 1), observation(3, True, 1),
               observation(4, count=1), observation(5, True, 1)]
    original = deepcopy(history)
    rows = classify(1, history)
    assert len(rows) == len(history)
    for stop in range(len(history) + 1):
        assert classify(1, history[:stop]) == rows[:stop]
    assert rows[3] == unbounded(4, "peace")
    assert rows[4]["corroborated"] is False
    rows[1]["status"] = "changed"
    assert rows[2]["status"] == "young"
    assert classify(1, history)[1]["status"] == "young"
    assert history == original


@pytest.mark.parametrize("patch", [
    {"turn": True}, {"turn": 0}, {"turn": 4.0}, {"view": None}, {"view": "f" * 63},
    {"view": "a" * 64 + "\n"}, {"view": "A" * 64}, {"view": "g" * 64},
    {"alive": [True]}, {"alive": [True, 1]}, {"alive": [0, True]}, {"alive": (True, True)},
    {"alive": [True, True, True]}, {"at_war": 0}, {"received_dow": False},
    {"received_dow": -1}, {"received_dow": 1.0}, {"minimum": True}, {"minimum": 8.0},
    {"minimum": 10}, {"war_started": 1},
])
def test_reject_malformed_or_extra_observation_fields(patch):
    with pytest.raises(ValueError):
        classify(0, [dict(observation(4), **patch)])


@pytest.mark.parametrize("seat", [True, False, 0.0, -1, 2])
def test_strict_duel_seat(seat):
    with pytest.raises(ValueError):
        classify(seat, [])


@pytest.mark.parametrize("history", [
    None, {}, [None], [{}], [observation(4), observation(4)], [observation(4), observation(3)],
])
def test_reject_malformed_or_unordered_history(history):
    with pytest.raises(ValueError):
        classify(0, history)
