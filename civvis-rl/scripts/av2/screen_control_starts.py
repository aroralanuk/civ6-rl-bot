"""Offline accounting for one fresh, serial Task 29 Screen1 native control stream (HOLD)."""
from collections.abc import Sequence

from . import interventions, screen_pairs, screen_panel, screen_starts
from .causes import compact, require


_PREFIX = b"av2_screen_controls start "


def project(seeds):
    """Project the 72 N markers for independently authorized, ordered Screen1 maps."""
    require(isinstance(seeds, Sequence), "expected an ordered Screen1 sequence")
    seeds = list(seeds)
    starts = [dict(key=key, arm="N") for key in interventions.screen_keys(seeds)]
    require(seeds == sorted(seeds) and len(starts) == 72, "unexpected Screen1 scope or order")
    return starts


def verify(path, seeds, stderr, *, expected_sha256):
    """Return screen_panel.verify assignments after matching every start and record.

    The caller authenticates the roster, build, complete fresh log and independent
    file commitment. A marker alone records only an attempted native reset.
    """
    starts = project(seeds)
    if isinstance(stderr, bytes):
        stderr = stderr.decode()
    require(isinstance(stderr, str) and stderr.endswith("\n"), "expected complete stderr")
    markers = (line.encode() for line in stderr.split("\n") if screen_starts._START.search(line))
    for i, start in enumerate(starts, 1):
        require(next(markers, None) == _PREFIX + compact(start), f"missing or invalid native start {i}")
    require(next(markers, None) is None, "extra native start marker")

    # read_controls preserves file order and detaches each checked assignment
    # while hashing the same bytes. Never reopen the file to recover its order.
    fixed = screen_panel.read_controls(path, seeds, expected_sha256=expected_sha256)
    for i, (start, assignment) in enumerate(zip(starts, fixed, strict=True), 1):
        require(screen_pairs._matches_key(assignment[0], start["key"]), f"wrong native record at start {i}")
    return fixed
