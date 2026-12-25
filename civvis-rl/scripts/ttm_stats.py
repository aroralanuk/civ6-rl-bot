"""Paired TTM inference. Only the map bootstrap can pass the win-rate gate.

Matrices have one row per map and one column per (seat, replicate). Modes
are never pooled. Score, cities and power use teacher minus rival in each arm.
"""

import argparse
from collections import Counter
import itertools
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

MANIFESTS = Path(__file__).resolve().parents[2] / "manifests"
CIVVIS = (MANIFESTS / "civvis_pin.txt").read_text().strip()
LO, HI = json.loads((MANIFESTS / "splits.json").read_text())["dev"]
DEV = range(LO, HI + 1)
CALIBRATION = range(300_000, 300_200)
RESAMPLES = 10_000
MODES = ("omniscient", "fog_honest")


def interval(paired):
    """Map-cluster percentile interval, sorting maps before resampling.

    Sum integer win differences before dividing by pair count to avoid a
    roundoff-induced PASS exactly on the equivalence margin.
    """
    maps = paired.sum(axis=1)
    sampled = np.random.default_rng(0).choice(maps, (RESAMPLES, len(maps)))
    limits = np.quantile(sampled.sum(axis=1), [0.025, 0.975])
    return (maps.sum() / paired.size, *(limits / paired.size))


def classify(bounds, margin):
    lo, hi = bounds
    if -margin < lo and hi < margin:
        return "PASS"
    if lo >= margin or hi <= -margin:
        return "FAIL"
    return "INCONCLUSIVE"


def sign_flip(paired):
    """Two-sided paired test with one random sign per map, including ties."""
    maps = paired.sum(axis=1)
    signs = np.random.default_rng(0).choice([-1, 1], (RESAMPLES, len(maps)))
    extreme = np.count_nonzero(abs(signs @ maps) >= abs(maps.sum()))
    return (1 + extreme) / (RESAMPLES + 1)


def mcnemar(plus, minus):
    """Exact two-sided binomial p value conditional on discordant pairs."""
    n = plus + minus
    tail = sum(math.comb(n, k) for k in range(min(plus, minus) + 1))
    return min(1.0, 2 * tail / (1 << n))


def tango(plus, minus, n):
    """Invert the matched-pair score statistic (unclustered diagnostic).

    For a fixed risk difference d, the probabilities for TTM only, native
    only and ties are (q+d)/2, (q-d)/2 and 1-q. The restricted MLE of q
    is the larger root of the trinomial likelihood score equation.
    """
    observed = (plus - minus) / n
    discordant = (plus + minus) / n
    z = 1.959963984540054

    def endpoint(outside):
        inside = observed
        for _ in range(60):
            d = (inside + outside) / 2
            b = discordant + observed * d
            c = observed * d - (1 - discordant) * d**2
            q = (b + math.sqrt(max(0, b * b - 4 * c))) / 2
            if n * (observed - d) ** 2 <= z**2 * (q - d**2):
                inside = d
            else:
                outside = d
        return inside

    return endpoint(-1.0), endpoint(1.0)


def read_study(path):
    """Reject partial sweeps, switched builds, wrong salts and pooled modes."""
    pairs = {}
    design = None
    with path.open() as stream:
        for line_number, line in enumerate(stream, 1):
            row = json.loads(line)
            if row["contract"] != "civvis-rl/2" or row["civvis_commit"] != CIVVIS:
                raise ValueError(f"line {line_number}: wrong contract or CIVVIS pin")
            current = row["opp"], row["max_turns"], row["build"]
            if design is None:
                design = current
            if current != design:
                raise ValueError(f"line {line_number}: mixed builds or studies")
            key = row["fog_honest"], row["seed"], row["seat"], row["replicate"]
            if type(key[0]) is not bool or any(type(v) is not int for v in key[1:]):
                raise ValueError(f"line {line_number}: invalid mode, seed, seat or replicate")
            if key in pairs:
                raise ValueError(f"line {line_number}: duplicate pair {key}")
            for name in ("native", "ttm"):
                arm = row[name]
                winner = arm["winner"]
                if winner is not None and (type(winner) is not int or winner not in (0, 1)):
                    raise ValueError(f"line {line_number}: invalid {name} winner")
                for field in ("score", "cities", "power"):
                    if len(arm[field]) != 2 or not all(map(math.isfinite, arm[field])):
                        raise ValueError(f"line {line_number}: invalid {name} {field}")
            pairs[key] = row
    if design is None:
        raise ValueError("empty sweep")
    opp, turns, _ = design
    if (opp, turns) not in {("Basic", 100), ("Basic", 250), ("Random", 100)}:
        raise ValueError(f"unregistered study {opp} T{turns}")
    seeds = {key[1] for key in pairs}
    maps = CALIBRATION if (opp, turns) == ("Basic", 250) and seeds <= set(CALIBRATION) else DEV
    reps = range(6 if opp == "Random" else 1)
    expected = set(itertools.product((False, True), maps, (0, 1), reps))
    if expected != pairs.keys():
        missing = sorted(expected - pairs.keys())
        extra = sorted(pairs.keys() - expected)
        raise ValueError(f"expected {len(expected)} paired rows, got {len(pairs)}"
                         f", first missing {missing[:1]}, first extra {extra[:1]}")
    return opp, turns, maps, [pairs[key] for key in sorted(pairs)]


def report_coverage(rows):
    requested, covered, items = Counter(), Counter(), Counter()
    progress = decisions = turns = refusals = fallback = 0
    for row in rows:
        cov = row["coverage"]
        requested.update(cov["requested"])
        covered.update(cov["covered"])
        items.update(cov["produce"])
        progress += cov["move_to_progress"]
        decisions += cov["decisions"]
        turns += cov["turns"]
        refusals += len(cov["refusals"])
        fallback += cov["capture_fallbacks"]
    if turns <= 0 or decisions < turns or requested.total() <= 0:
        raise ValueError("empty teacher coverage")
    if covered - requested or items.total() != requested["produce"]:
        raise ValueError("inconsistent teacher coverage")
    print(f"  TTM covered {covered.total()}/{requested.total()}"
          f" ({covered.total()/requested.total():.2%})")
    print("  covered/requested by kind", " ".join(
        f"{kind}={covered[kind]}/{n}" for kind, n in requested.most_common()))
    print("  teacher Produce frequencies", " ".join(
        f"{key}={n}" for key, n in items.most_common()))
    print(f"  MoveTo requested {requested['move_to']}, made progress {progress},"
          f" reached target {covered['move_to']}, capture fallbacks {fallback}")
    print(f"  decisions per turn {decisions}/{turns} ({decisions/turns:.3f}),"
          f" refused {refusals}/{decisions} ({refusals/decisions:.4%})")


def summarize(rows, n_maps, mode, margin, diagnostic):
    def matrix(values):
        return np.asarray(values).reshape(n_maps, -1)

    def wins(arm):
        return matrix([int(r[arm]["winner"] == r["seat"]) for r in rows])

    native, ttm = wins("native"), wins("ttm")
    paired = ttm - native
    mean, low, high = interval(paired)
    status = "DIAGNOSTIC" if diagnostic else classify((low, high), margin)
    print(f"{mode}: {status} | native {native.sum()}/{len(rows)}"
          f" vs TTM {ttm.sum()}/{len(rows)}, delta {mean*100:+.3f} pp,"
          f" map-clustered 95% CI [{low*100:+.3f}, {high*100:+.3f}] pp,"
          f" sign-flip p={sign_flip(paired):.5f}")
    plus = int((paired == 1).sum())
    minus = int((paired == -1).sum())
    lo, hi = tango(plus, minus, len(rows))
    print(f"  secondary unclustered TTM-only {plus}, native-only {minus},"
          f" McNemar p={mcnemar(plus, minus):.5f}, Tango 95% CI"
          f" [{100*lo:+.3f}, {100*hi:+.3f}] pp")
    def gap(row, arm, field):
        teacher, rival = row[arm][field]
        return teacher - rival

    for field in ("score", "cities", "power"):
        delta = matrix([gap(r, "ttm", field) - gap(r, "native", field) for r in rows])
        diff, lo, hi = interval(delta)
        print(f"  {field} lead change {diff:+.3f}, map-clustered 95% CI [{lo:+.3f}, {hi:+.3f}]")
        if diagnostic and field == "score":
            native_mean = np.mean([r["native"]["score"][0] for r in rows])
            warning = "WARNING" if hi < -0.15 * native_mean else "ok"
            print(f"  score diagnostic {warning}, native mean {native_mean:.3f},"
                  f" warning threshold {-0.15*native_mean:.3f}")
    report_coverage(rows)
    return status


def synthetic_row(seed, fog, seat, win):
    draw = dict(winner=None, score=[10, 9], cities=[2, 1], power=[3, 1])
    coverage = dict(requested={"move": 1}, covered={"move": 1}, produce={},
                    move_to_progress=0, decisions=1, turns=1, refusals=[], capture_fallbacks=0)
    return dict(contract="civvis-rl/2", civvis_commit=CIVVIS, build="fixture", opp="Basic",
                max_turns=250, seat=seat, seed=seed, replicate=0, fog_honest=fog, native=draw,
                ttm=dict(draw, winner=seat if win else None), coverage=coverage)


def selftest():
    # All 12 pairs on each map move together. Resampling 600 pairs would
    # falsely pass equivalence. There are only 50 independent units here.
    paired = np.repeat(np.r_[np.ones(5), -np.ones(5), np.zeros(40)], 12).reshape(50, 12)
    assert interval(paired) == (0, -0.12, 0.12)
    assert interval(paired.reshape(-1, 1)) == (0, -22 / 600, 21 / 600)
    assert interval(np.array([[1, 0], [0, 0]])) == (0.25, 0, 0.5)
    assert classify((-0.099, 0.099), 0.1) == "PASS"
    assert classify((-0.1, 0), 0.1) == "INCONCLUSIVE"
    assert classify((0, 0.1), 0.1) == "INCONCLUSIVE"
    assert classify((-0.5, -0.2), 0.1) == "FAIL"
    assert classify((0.2, 0.5), 0.1) == "FAIL"

    assert sign_flip(paired) == 1.0
    assert mcnemar(0, 0) == 1.0
    assert mcnemar(0, 6) == 1 / 32
    z_squared = 1.959963984540054**2
    bound = z_squared / (100 + z_squared)
    np.testing.assert_allclose(tango(0, 0, 100), [-bound, bound])
    np.testing.assert_allclose(tango(100, 0, 100), [1 - 2 * bound, 1])
    np.testing.assert_allclose(tango(15, 3, 100), -np.array(tango(3, 15, 100))[::-1])

    # Exercise the public CLI and both teacher modes with synthetic train
    # fixtures in the pre-registered calibration layout. A single failing
    # mode must fail the process, even when the other mode passes.
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "pairs.jsonl"
        for expected, wins in [("PASS", 0), ("INCONCLUSIVE", 20), ("FAIL", 200)]:
            with path.open("w") as stream:
                for seed in range(300_000, 300_200):
                    for fog in (False, True):
                        for seat in (0, 1):
                            row = synthetic_row(seed, fog, seat, fog and seed - 300_000 < wins)
                            print(json.dumps(row), file=stream)
            cmd = [sys.executable, __file__, "--require-pass", "--margin-pp", "10", str(path)]
            run = subprocess.run(cmd, capture_output=True, text=True)
            assert run.returncode == int(expected != "PASS"), run.stderr
            assert f"fog_honest: {expected}" in run.stdout, run.stdout
        with path.open("a") as stream:
            print(json.dumps(row), file=stream)
        run = subprocess.run(cmd, capture_output=True, text=True)
        assert run.returncode == 2 and "duplicate" in run.stderr, run.stderr
        path.write_text(json.dumps(row) + "\n")
        run = subprocess.run(cmd, capture_output=True, text=True)
        assert run.returncode == 2 and "missing" in run.stderr, run.stderr
    print("ttm_stats selftest passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--selftest", action="store_true")
    mode.add_argument("--require-pass", action="store_true")
    mode.add_argument("--diagnostics-only", action="store_true")
    parser.add_argument("--margin-pp", type=float, default=10)
    parser.add_argument("file", type=Path, nargs="?")
    args = parser.parse_args()
    if args.selftest:
        selftest()
        return 0
    if args.file is None:
        parser.error("expected a JSONL sweep")
    if args.margin_pp != 10:
        parser.error("the pre-registered equivalence margin is 10 pp")
    try:
        opp, turns, maps, pairs = read_study(args.file)
        diagnostic = (opp, turns) == ("Basic", 100)
        if args.require_pass and diagnostic:
            parser.error("Basic T100 is diagnostic only")
        if args.diagnostics_only and not diagnostic:
            parser.error("diagnostics-only is reserved for Basic T100")
        print(f"{opp} T{turns}, {len(maps)} maps, seeds {maps.start}..{maps.stop}")
        print("Historical P0-5 native pilot, 10 maps, Advanced mirror, seat 0,"
              " native legality and 17 kinds: 15496/17083 (90.71%). Separate from TTM below.")
        statuses = []
        for fog, label in enumerate(MODES):
            rows = [row for row in pairs if row["fog_honest"] == fog]
            statuses.append(summarize(rows, len(maps), label, args.margin_pp / 100, diagnostic))
        if maps == DEV and turns == 250 and "INCONCLUSIVE" in statuses:
            print("Basic T250 requires the pre-registered 300000..300200 calibration for"
                  " inconclusive modes. Retain the dev intervals and any failures.")
        return int(args.require_pass and any(status != "PASS" for status in statuses))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(f"{args.file}: {error}")


if __name__ == "__main__":
    sys.exit(main())
