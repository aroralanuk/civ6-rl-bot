"""Regenerate the Task 16 Markdown report from the four registered studies."""

import argparse
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from ttm_stats import (
    CALIBRATION, CIVVIS, DEV, MARGIN_PP, WinSummary, coverage_counts, lead_interval,
    mcnemar, read_study, score_diagnostic, tango, win_summary,
)

# Order determines the columns of the two wide tables.
STUDIES = {
    "A": ("ttm_random.jsonl", "Random", 100, DEV),
    "B": ("ttm_basic_t100.jsonl", "Basic", 100, DEV),
    "C": ("ttm_basic_t250.jsonl", "Basic", 250, DEV),
    "D": ("ttm_basic_t250_cal200.jsonl", "Basic", 250, CALIBRATION),
}


@dataclass
class Column:
    study: str
    mode: str
    rows: list
    wins: WinSummary
    requested: Counter
    covered: Counter
    items: Counter

    @property
    def label(self):
        return f"{self.study} {self.mode}"

    def military(self, arm):
        # The runner exports the judge verdict for the teacher seat.
        total = 0
        for row in self.rows:
            verdict = row[arm]["verdict"]
            if type(verdict) is not int or verdict not in range(7):
                raise ValueError(f"{self.label}: invalid {arm} verdict")
            if verdict == 0:
                if row[arm]["winner"] != row["seat"]:
                    raise ValueError(f"{self.label}: military win for a non-winning seat")
                total += 1
        return total


def read_columns(directory):
    columns = []
    builds = set()
    for study, (filename, opponent, cap, seeds) in STUDIES.items():
        opp, turns, maps, pairs = read_study(directory / filename)
        if (opp, turns, maps) != (opponent, cap, seeds):
            raise ValueError(f"{filename} contains the wrong study")
        builds.add((pairs[0]["repo_commit"], pairs[0]["build"]))
        for fog, name in [(False, "full"), (True, "fog")]:
            rows = [r for r in pairs if r["fog_honest"] == fog]
            wins = win_summary(rows, len(maps), MARGIN_PP / 100, diagnostic=study == "B")
            columns.append(Column(study, name, rows, wins, *coverage_counts(rows)))
    if len(builds) != 1:
        raise ValueError("the report requires one revision and build across all studies")
    return builds.pop(), columns


def table(header, rows):
    def line(cells):
        return "| " + " | ".join(map(str, cells)) + " |"

    return "\n".join([line(header), line(["---"] * len(header)), *map(line, rows)])


def verdict_row(col):
    w = col.wins
    return [col.label, len(col.rows), f"{w.native} → {w.ttm}",
            f"{col.military('native')} → {col.military('ttm')}",
            f"{100*w.mean:+.3f} [{100*w.low:+.3f}, {100*w.high:+.3f}]",
            f"{w.p_value:.5f}", w.status]


def secondary_row(col):
    w = col.wins
    lo, hi = tango(w.plus, w.minus, len(col.rows))
    return [col.label, w.plus, w.minus, f"{mcnemar(w.plus, w.minus):.4g}",
            f"[{100*lo:.3f}, {100*hi:.3f}]"]


def diagnostic_row(col):
    def display(bounds):
        mean, lo, hi = bounds
        return f"{mean:+.2f} [{lo:+.2f}, {hi:+.2f}]"

    score, cities, power = (lead_interval(col.rows, len(DEV), field)
                            for field in ("score", "cities", "power"))
    _, threshold, status = score_diagnostic(col.rows, score[2])
    return [col.label, display(score), f"{threshold:.3f}", status, display(cities), display(power)]


def execution_row(col):
    coverage = [r["coverage"] for r in col.rows]
    progress = sum(c["move_to_progress"] for c in coverage)
    decisions = sum(c["decisions"] for c in coverage)
    turns = sum(c["turns"] for c in coverage)
    refusals = sum(len(c["refusals"]) for c in coverage)
    return [col.label, f"{col.covered.total() / col.requested.total():.2%}",
            f"{col.requested['move_to']} / {progress} / {col.covered['move_to']}",
            f"{decisions/turns:.3f}", f"{refusals} / {decisions}"]


def order_table(columns, production=False):
    heading = "Item" if production else "Action"
    counts = [c.items if production else c.requested for c in columns]
    keys = set().union(*counts)
    rows = []
    for key in sorted(keys, key=lambda k: (-sum(c[k] for c in counts), k)):
        if production:
            cells = [c.items[key] for c in columns]
        else:
            cells = [f"{c.covered[key]}/{c.requested[key]}" if c.requested[key] else "–"
                     for c in columns]
        rows.append([key, *cells])
    return table([heading, *(c.label for c in columns)], rows)


def render(directory):
    (revision, build), columns = read_columns(directory)
    studies = ", ".join(f"[{label}]({details[0]})" for label, details in STUDIES.items())
    # C5 RandomAi receives splitmix64(seed ^ salt ^ opponent_seat).
    random_rows = next(c.rows for c in columns if c.study == "A")
    inputs = {r["seed"] ^ r["replicate"] ^ (1 - r["seat"]) for r in random_rows}
    failures = [c.label for c in columns if c.study in ("A", "C") and c.wins.status == "FAIL"]
    sections = ["# Teacher orders through the learner menu"]
    if failures:
        sections.append(f"**Teacher fidelity failed** in {', '.join(failures)}. "
                        "The comparison measures menu constraints and execution together.")
    sections.extend([
        f"Runner commit `{revision}`, binary `{build}`, CIVVIS `{CIVVIS}`, contract `civvis-rl/2`. "
        "These reruns use the automatic policy orders introduced in `b44471b`. "
        "The December 12 recordings in `d50eca2` used the earlier menu.",
        "A is RandomAI at 100 turns. B and C are BasicAI at 100 and 250 turns. "
        "D repeats C on 200 calibration maps. A–C reuse the same 50 development maps. "
        "Full and fog denote omniscient and fog-aware teachers. Both seats are included. "
        f"Paired records are available for {studies}.",
        "## Win-rate verdicts",
        "Wins are native → through-menu. The registered comparison uses CIVVIS winners. "
        "The military column separately counts the teacher’s military-capital wins (verdict 0). "
        "Differences are through-menu minus native in percentage points. PASS requires the "
        "entire map-clustered 95% interval strictly inside ±10 points. FAIL requires the "
        "interval entirely at or beyond either margin. Other results are INCONCLUSIVE. "
        "B is diagnostic only. Calibration cannot reverse a development failure.",
        table(["Study", "Pairs", "CIVVIS wins", "Military wins", "Difference [95% CI] (pp)",
               "Sign-flip p", "Verdict"], map(verdict_row, columns)),
    ])
    for col in columns:
        if col.wins.warning:
            sections.append(f"**{col.label}** — {col.wins.warning}")
    sections.extend([
        "A PASS alone does not establish a capable policy. Intervals use 10,000 bootstrap "
        "resamples of whole maps with seed 0. Sign flips are paired by map. Study A uses six "
        f"salts per seat, but XOR seeding gives only {len(inputs)} distinct opponent RNG "
        f"inputs across {len(random_rows)} pairs per mode. "
        "These are reused study maps, so the results do not establish unseen-map performance.",
        "## BasicAI at 100 turns",
        "Changes in the teacher’s lead over the rival are through-menu minus native, "
        "with 95% map intervals. A score warning means the upper bound falls below "
        "−15% of native mean score. It has no effect on the win-rate gate.",
        table(["Study", "Score lead", "Threshold", "Score diagnostic", "City lead", "Power lead"],
              (diagnostic_row(c) for c in columns if c.wins.status == "DIAGNOSTIC")),
        "## Orders executed / requested",
        "A dash means the teacher never requested the order. The denominator includes "
        "the remaining orders after an earlier divergence ended the turn. A logged EndTurn "
        "counts as missed if the environment already advanced. A synthetic fallback never "
        "counts as a teacher order. An expanded MoveTo counts as covered if the unit reached "
        "its target on the returned board.",
        table(["Study", "Covered", "MoveTo requests / progress / arrivals", "Decisions per turn",
               "Refusals / decisions"], map(execution_row, columns)),
        order_table(columns),
        "## Requested production items",
        "These counts include the teacher’s unexecuted orders.",
        order_table(columns, production=True),
        "## Secondary win diagnostics",
        "These calculations treat pairs as independent and ignore map clustering. "
        "Only the map intervals above determine the verdict.",
        table(["Study", "Menu only", "Native only", "McNemar p", "Tango 95% CI (pp)"],
              map(secondary_row, columns)),
        "## Reproduction",
        "See the [study commands](../scripts/ttm.md) to rerun the games. To regenerate "
        "this report from the committed records, run "
        "`python scripts/ttm_report.py results` from `civvis-rl`.",
    ])
    return "\n\n".join(sections) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="directory with the four JSONL files")
    args = parser.parse_args()
    try:
        print(render(args.directory), end="")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
