"""Section 7.1 synthetic statistics only. No fitting, games or map allocations."""

import pytest

from scripts.av2 import purchase_rollouts as probe


def schedule():
    # Opaque panel ordinals preserve the frozen map ordering. No simulator seed.
    return [(100 + i, i % 2) for i in range(32)]


def records(success=lambda i, branch, fit, repeat, policy: policy == "clone"):
    for i, (panel, seat) in enumerate(schedule()):
        for branch in ("blocked", "open"):
            for fit in (11, 12, 13):
                for repeat in range(4):
                    for policy in ("clone", "uniform", "prior", "shuffled"):
                        hit = success(i, branch, fit, repeat, policy)
                        yield dict(panel=panel, seat=seat, branch=branch, fit=fit, repeat=repeat,
                                   policy=policy, draw=(i*1000 + (branch == "open")*100 + 4*fit + repeat),
                                   first_failure=None if hit else "deploy", decisions=3, refusals=0)


def test_registered_twenty_eight_four_example():
    def hit(i, branch, fit, repeat, policy):
        if policy == "uniform":
            return 20 <= i < 28
        return policy == "clone" and i < 20

    report = probe.evaluate(schedule(), records(hit))
    assert report["sampled"] == "INCONCLUSIVE"
    for r in report["branches"].values():
        clone = r["clone"]
        assert clone["successes"] == 240
        assert clone["rate"] == 0.625
        assert clone["map_successes"] == [12]*20 + [0]*12
        compared = clone["vs"]["uniform"]
        assert compared["interval"] == [0.375, .0625, .65625]
        assert compared["status"] == "INCONCLUSIVE"
        assert clone["vs"]["prior"]["status"] == "PASS"


def test_full_support_and_first_failure_counts():
    rows = list(records())
    for r in rows:
        if r["policy"] != "clone":
            if r["branch"] == "blocked":
                r.update(first_failure="enable", decisions=1, refusals=1)
            else:
                r.update(first_failure="birth", decisions=1)
    report = probe.evaluate(reversed(schedule()), reversed(rows))
    assert report["sampled"] == "PASS" and report["clearance"] == "HOLD"
    assert report["maps"] == 32
    assert report["shuffled"] == "FAIL"
    blocked = report["branches"]["blocked"]
    assert blocked["clone"]["decisions"] == 384*3
    assert blocked["clone"]["per_fit"] == [1, 1, 1]
    assert blocked["prior"]["first_failure"]["enable"] == blocked["prior"]["refusals"] == 384
    assert blocked["prior"]["rates"] == dict(enable=0, buy=None, birth=None, deploy=None)
    opened = report["branches"]["open"]
    assert opened["prior"]["rates"] == dict(buy=1, birth=0, deploy=None)
    assert opened["clone"]["rates"] == dict(buy=1, birth=1, deploy=1)
    assert opened["uniform"]["successes"] == 0
    assert report == probe.evaluate(schedule(), iter(rows))


@pytest.mark.parametrize("reason", ["second_fit", "always_move", "shuffled", "prior", "uniform"])
def test_no_pooling_branches_fits_or_controls(reason):
    def hit(i, branch, fit, repeat, policy):
        if policy != "clone":
            return policy == reason
        if reason == "second_fit":
            return fit == 11 or i < 18
        return reason != "always_move" or branch == "blocked"

    report = probe.evaluate(schedule(), records(hit))
    assert report["sampled"] == "FAIL"
    if reason == "second_fit":
        assert report["branches"]["blocked"]["clone"]["rate"] > .60
    if reason == "shuffled":
        assert report["shuffled"] == "PASS"


def test_shuffled_interval_overlap_does_not_establish_a_failed_control():
    def hit(i, branch, fit, repeat, policy):
        return policy == "clone" or policy == "shuffled" and i < 20 or policy == "prior" and 20 <= i < 28

    report = probe.evaluate(schedule(), records(hit))
    assert report["shuffled"] == report["sampled"] == "INCONCLUSIVE"


@pytest.mark.parametrize("fault", ["missing", "extra", "one_map", "seat", "draw", "draw_reused",
                                   "wrong_panel", "wrong_fit", "wrong_policy", "repeat", "bool",
                                   "unscored", "no_enable", "late", "too_few", "too_many", "refused",
                                   "zero_credit", "privileged", "duplicate_panel", "unbalanced", "sparse"])
def test_invalid_receipts_never_return_a_gate(fault):
    roster = schedule()
    rows = list(records())
    if fault == "missing":
        rows.pop()
    elif fault == "extra":
        rows.append(rows[0])
    elif fault == "one_map":
        rows = [r for r in rows if r["panel"] == 100] * 32
    elif fault == "seat":
        rows[0]["seat"] = 1
    elif fault == "draw":
        rows[2]["draw"] += 1
    elif fault == "draw_reused":
        for r in rows[4:8]:
            r["draw"] = rows[0]["draw"]
    elif fault == "wrong_panel":
        rows[0]["panel"] = 0
    elif fault == "wrong_fit":
        rows[0]["fit"] = 14
    elif fault == "wrong_policy":
        rows[0]["policy"] = "greedy"
    elif fault == "repeat":
        rows[0]["repeat"] = 4
    elif fault == "bool":
        rows[0]["repeat"] = False
    elif fault == "unscored":
        del rows[0]["first_failure"]
    elif fault == "no_enable":
        next(r for r in rows if r["branch"] == "open")["first_failure"] = "enable"
    elif fault == "late":
        rows[0]["first_failure"] = "recover_later"
    elif fault == "too_few":
        rows[0]["decisions"] = 2
    elif fault == "too_many":
        rows[1]["decisions"] = 7
    elif fault == "refused":
        rows[1]["refusals"] = 4
    elif fault == "zero_credit":
        rows[1]["decisions"] = 0
    elif fault == "privileged":
        rows[0]["teacher_label"] = 1
    elif fault == "duplicate_panel":
        roster[-1] = roster[1]
    elif fault == "unbalanced":
        roster[1] = (101, 0)
    elif fault == "sparse":
        roster.pop()
    with pytest.raises(ValueError):
        probe.evaluate(roster, rows)


def test_terminal_before_first_decision_is_an_unconditional_miss():
    rows = list(records())
    for r in rows[:4]:
        r.update(first_failure="enable", decisions=0)
    opened = next(r for r in rows if r["branch"] == "open")
    opened.update(first_failure="buy", decisions=0)
    for branch in probe.evaluate(schedule(), rows)["branches"].values():
        assert branch["clone"]["starts"] == 384
        assert branch["clone"]["successes"] == 383
