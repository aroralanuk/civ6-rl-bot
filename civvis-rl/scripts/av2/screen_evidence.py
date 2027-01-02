"""Offline structural checks for a closed, fresh serial Task 29 Screen1 sweep (HOLD)."""
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
import re

from . import causes, interventions, screen_pairs, screen_shards, screen_starts
from .causes import require, uint


def _manifests(directory, seeds):
    require(not directory.is_symlink() and directory.is_dir() and not directory.name.endswith(".partial"),
            "expected a closed Screen1 directory")
    folders = sorted(directory.iterdir())
    require(len(folders) == 112, "expected exactly 112 Screen1 runs")
    expected = {"run.json", *map(str, seeds)}
    manifests = {}
    for folder in folders:
        require(re.fullmatch("[0-9a-f]{64}", folder.name) and not folder.is_symlink() and folder.is_dir(),
                f"unexpected Screen1 run directory {folder}")
        entries = list(folder.iterdir())
        require({p.name for p in entries} == expected and all(
            not p.is_symlink() and (p.is_file() if p.name == "run.json" else p.is_dir()) for p in entries),
            f"expected one manifest and the closed Screen1 map directories in {folder}")
        manifests[folder.name] = (folder / "run.json").read_bytes()
    return manifests


def _verify_pairs(directory, seeds, specs, starts, check_pair):
    # screen_pairs.verify pulls one use then one outcome. Keep just that row
    # pending, leaving the event group in the suspended shard reader.
    pending = []

    def uses():
        for run, spec in specs.items():
            for seed in seeds:
                path = directory / run / str(seed)
                for use, row, events in screen_shards.iter_shard(path, run, spec, seed):
                    pending.append((run, row))
                    yield run, use
                    # The next pull (including the final EOF probe) follows
                    # the pair checks and resumes this shard through its checksum.
                    require(not pending, "unmatched Screen1 outcome")
                    if check_pair is not None:
                        result = check_pair(run, spec, use, row, events)
                        require(result is None or result is True,
                                f"failed Screen1 semantic check for {run} {use}")
                    del events

    def outcomes():
        while pending:
            yield pending.pop()

    with closing(uses()) as stream:
        return screen_pairs.verify(starts, stream, outcomes())


def verify(directory, seeds, stderr, *, build_sha256, protocol_sha256, split_sha256,
           inputs_sha256, check_pair=None):
    """Verify one immutable interventions/ directory and return counts on success.

    Supply independently established ordered seeds and commitments, plus the
    complete fresh serial stderr (bytes or text). The caller establishes custody,
    freshness and authorization and checks treatment-specific semantics.

    Optional check_pair(run, spec, use, row, events) receives each joined case
    in dispatch order. Treat the records as read-only. Return None or True on
    success, otherwise raise or return False. Do not publish results before
    verify returns. A later record or even the last shard checksum can
    invalidate all previous callbacks.
    """
    require(isinstance(seeds, Sequence) and len(seeds) == 12 and all(uint(seed) for seed in seeds),
            "expected 12 ordered Screen1 seed IDs")
    seeds = tuple(seeds)
    directory = Path(directory)
    manifests = _manifests(directory, seeds)
    # Authenticate the very bytes we decode. Re-encoding first would erase
    # changes such as trailing whitespace in a run.json.
    interventions.screen_manifests(
        seeds, manifests.items(), build_sha256=build_sha256, protocol_sha256=protocol_sha256,
        split_sha256=split_sha256, inputs_sha256=inputs_sha256, workers=1)
    specs = {run: causes.decode(data) for run, data in manifests.items()}
    starts = screen_starts.verified_starts(seeds, specs, stderr)
    pairs = _verify_pairs(directory, seeds, specs, starts, check_pair)
    return dict(runs=len(specs), shards=len(specs) * len(seeds), pairs=pairs, starts=len(starts))
