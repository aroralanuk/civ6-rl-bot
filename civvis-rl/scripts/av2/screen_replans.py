"""Joint comparisons of additional plans against three matched continuations.

Only screen_panel.verify can establish the complete grid and its independent
controls. This optional second pass reads four histories at a time from the
same immutable shards. It never opens a roster or assigns causal credit.
"""
from contextlib import closing, ExitStack
from pathlib import Path

from . import causes, continuations, interventions, screen_shards
from .causes import require


def _compare_cases(reports):
    """Keep the first selection and the whole-frame recovery indicator distinct."""
    cases, cells = [], {}
    for report in reports:
        cases.append(_record(report, cells))
        del report  # includes the selected offers and raw control proposals
    return cases, list(cells.values())


def _record(report, cells):
    case = _case(report)
    for frame in report["records"]:
        selection = frame["selection"]
        labels = dict(recovered=frame["recovered"], source=selection and selection["source"],
                      refused=selection and selection["refused"])
        for role in report["controls"]:
            match = frame[role]
            # Preserve absence of evidence. A later agreement cannot
            # restore the common prefix lost on an earlier order.
            labels[role] = {k: match[k] for k in (
                "relation", "reason", "source", "same_action", "same_after", "same_proposal",
                "offered_by_control", "refused") if k in match}
        cell = causes.compact(labels, sort=True)
        witness = dict(turn=frame["turn"], plan=frame["plan"], decision=selection and selection["decision"])
        if cell not in cells:
            cells[cell] = dict(labels, frames=0, first=dict(key=report["key"], **witness),
                               comparison=len(cells))
        cells[cell]["frames"] += 1
        # An index into this arm's comparison cells preserves every
        # witness without retaining the (potentially uncapped) offers.
        case["frames"].append(dict(witness, comparison=cells[cell]["comparison"]))
    return case


def _case(report):
    peers = {}
    for role, comparison in report["comparisons"].items():
        split = comparison["first_split"]
        peers[role] = {k: comparison[k] for k in (
            "matched_choices", "aligned_choices", "proposal_matches", "same_summary",
            "same_economy", "same_terminal", "same_outcome")}
        peers[role].update(split=split["relation"], decision=split.get("decision"))
    return dict(key=report["key"], extra_plans=report["extra_plans"], recovered=report["recovered"],
                peers=peers, frames=[], legacy_vs_zero=report["legacy_vs_zero"])


class Index:
    """Keep run identities and small checksum commitments, never the grid of menus."""

    def __init__(self, directory):
        self.directory = Path(directory)
        variants = interventions.contrast_plan()["variants"]
        self.controls = {n: continuations.controls(n) for n, v in variants.items() if v.get("extra")}
        self.needed = set(self.controls)
        for refs in self.controls.values():
            self.needed.update(refs.values())
        self.maps = {}

    def record(self, run, spec, key):
        variant = spec["design"]["variant"]
        if variant not in self.needed:
            return
        slot = variant, key["opp"], key["seed"]
        if slot not in self.maps:
            path = self.directory / run / str(key["seed"])
            self.maps[slot] = run, causes.compact(spec), causes.sha(path / "sha256.json")
        require(run == self.maps[slot][0], "multiple runs for one planner and matchup")

    def read(self, variant, opp, seed):
        slot = variant, opp, seed
        require(slot in self.maps, "missing verified planner shard")
        run, spec, stamp = self.maps[slot]
        path = self.directory / run / str(seed)
        manifest = path / "sha256.json"
        require(causes.sha(manifest) == stamp, "planner shard changed between passes")
        for _, row, events in screen_shards.iter_shard(path, run, causes.decode(spec), seed):
            yield dict(row=row, events=events)
            del row, events
        require(causes.sha(manifest) == stamp, "planner shard changed during comparison")

    def _reports(self, name, opp, seeds):
        names = [name, *self.controls[name].values()]
        for seed in seeds:
            with ExitStack() as stack:
                arms = [stack.enter_context(closing(self.read(n, opp, seed))) for n in names]
                # Exhaust each shard through its final checksum, even when
                # every game ends before the first teacher decision.
                while True:
                    # zip caches the previous tuple while fetching a new one.
                    # Drop each group before resuming any of the four readers.
                    group = {n: next(stream, None) for n, stream in zip(names, arms, strict=True)}
                    if all(case is None for case in group.values()):
                        break
                    require(None not in group.values(), "different continuation stream lengths")
                    yield continuations.verified_compare(name, group)
                    del group

    def summarize(self, seeds, panels):
        results = {}
        total = 0
        for opp, panel in panels.items():
            results[opp] = {}
            for name, refs in self.controls.items():
                cases, counts = _compare_cases(self._reports(name, opp, seeds))
                extra = sum(c["frames"] for c in counts)
                recovered = sum(c["frames"] for c in counts if c["recovered"])
                treatment = panel["variants"][name]
                require(len(cases) == panel["pairs"]
                        and extra == treatment["replans"] == sum(c["extra_plans"] for c in cases)
                        and recovered == treatment["execution"]["recovered"] == sum(c["recovered"] for c in cases),
                        "planner comparisons disagree with verified panel")
                total += len(cases)
                results[opp][name] = dict(controls=refs, cases=cases, extra_plans=extra, recovered=recovered,
                                          comparisons=counts)
        return dict(schema="task29.screen1.continuations/1", promotion="HOLD", comparisons=total, panels=results)
