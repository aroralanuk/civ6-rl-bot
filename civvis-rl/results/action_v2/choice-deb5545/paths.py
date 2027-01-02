"""Follow Stock and One while the physical order histories still agree."""
from scripts.av2.causes import require, same
from scripts.av2.deployment import END


def _menu(step):
    if "menu" in step:
        return step["menu"]
    # The Rust callback accepts only Source::AutoSingle and verifies that
    # the sole order succeeds. Such a step has no learner index or menu.
    require(step["action"] == END and not step["refused"], "unexpected singleton")
    return [END]


def shared(runs, buy):
    """Count the first unequal choice as an opportunity, then stop pairing."""
    stock, one = runs
    require((stock["phase"], one["phase"]) == ("stock", "one"), "wrong menu comparison")
    counts = dict(decisions=0, appended=0, same=0, singleton_replaced=0, same_actions=0)
    for left, right in zip(stock["steps"] + stock["automatic"], one["steps"] + one["automatic"]):
        require(same(left["before"], right["before"]), "different board at common decision")
        a, b = _menu(left), _menu(right)
        extra = same(b, a + [buy])
        require(buy not in a and (extra or same(a, b)), "unexpected change to common menu")
        counts["decisions"] += 1
        counts["appended"] += extra
        counts["same"] += not extra
        counts["singleton_replaced"] += extra and len(a) == 1
        if not same(left["action"], right["action"]):
            break
        require(same(left["refused"], right["refused"]) and same(left["after"], right["after"]),
                "identical common action has different immediate effects")
        counts["same_actions"] += 1
    return counts
