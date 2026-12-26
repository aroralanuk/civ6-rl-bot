"""Preconfirmation power for joint pilot map vectors. See gates.json.

Use estimate(rows, roster) on validated pilot projections. Only the private
_simulate helper takes reduced dimensions for synthetic checks. The same
bootstrap counts apply to all statistics, in every scenario and panel.
"""

from collections import Counter
import math

import numpy as np

from scripts.av2 import gates


POWER = gates.SPEC["power"]
BOOTSTRAP = gates.SPEC["bootstrap"]
SCENARIOS = ("perfect", "empirical", "competent", "degraded", "zero")


def _bootstrap_counts(maps):
    """Exactly default_rng(0).choice(map_totals, (10000, maps)), as counts."""
    rng = np.random.default_rng(BOOTSTRAP["seed"])
    counts = np.empty((BOOTSTRAP["resamples"], maps), dtype=np.float32)
    for start in range(0, len(counts), 512):
        block = counts[start:start + 512]
        indices = rng.choice(maps, block.shape)
        indices += np.arange(len(block))[:, None] * maps
        block[:] = np.bincount(indices.ravel(), minlength=block.size).reshape(block.shape)
    return counts


def _panel_intervals(n, t, counts):
    """n[panel,map,pair,endpoint], t[scenario,panel,map,pair,endpoint].

    Float32 GEMM is exact here. Each dot product, including any partial
    sum, is integer-valued with absolute sum at most 500 * 12. Convert
    to integers before percentile interpolation, just like ttm_stats.
    """
    _, maps, width, _ = n.shape
    delta = (t - n).sum(axis=-2)
    twice_retained = (2 * n * t - n).sum(axis=-2)
    # [scenario, panel, statistic, endpoint, map occurrence]
    totals = np.moveaxis(np.stack([delta, twice_retained], axis=-2), 2, -1)
    columns = np.ascontiguousarray(totals, dtype=np.float32).reshape(-1, maps)
    sampled = (columns @ counts.T).astype(np.int16)
    limits = np.quantile(sampled, BOOTSTRAP["quantiles"], axis=1)
    intervals = np.column_stack((columns.sum(axis=1), limits.T)).reshape(*totals.shape[:-1], 3)
    intervals /= maps * width
    intervals[..., 1, :, :] /= 2
    return intervals


def _panel_checks(n, t, counts):
    intervals = _panel_intervals(n, t, counts)
    native = n.sum(axis=-2)
    candidate = t.sum(axis=-2)
    return [[gates.checks(native[b], candidate[i, b], *intervals[i, b])
             for b in range(len(n))] for i in range(len(t))]


def _batches(pilot, panels, maps, block):
    """Resample complete joint vectors, keeping duplicate occurrences distinct."""
    rng = np.random.Generator(np.random.PCG64(POWER["seed"]))
    size = next(iter(pilot.values())).shape[1]
    draws = rng.choice(size, (panels, maps))
    # The same pair in X-L and X-V shares its thinning uniform. Flatten
    # within an occurrence in a fixed order independent of batching.
    layouts = {}
    width = 0
    for study in ("P-A", "P-C"):
        pairs = 2 * gates.SPEC["studies"][study[-1]]["replicates"]
        for mode in ("full", "fog"):
            layouts[study, mode] = slice(width, width + pairs)
            width += pairs
    for start in range(0, panels, block):
        selected = draws[start:start + block]
        uniforms = rng.random((*selected.shape, width))
        batch = {}
        for (study, comparison), data in pilot.items():
            n, empirical = data[:, selected]
            columns = layouts[study, comparison.split("/")[0]]
            u = uniforms[..., columns, None]  # Both endpoints erased together.
            batch[study, comparison] = n, dict(
                perfect=n, empirical=empirical, competent=n * (u < POWER["competent"]),
                degraded=n * (u < POWER["degraded"]), zero=np.zeros_like(n))
        yield batch


def _precision(data, maps):
    n, t = data
    result = {}
    for i, name in enumerate(gates.ENDPOINTS):
        native, candidate = n[..., i], t[..., i]
        support = int(native.any(axis=1).sum())
        cell = dict(native=int(native.sum()), candidate=int(candidate.sum()),
                    native_maps=support, candidate_maps=int(candidate.any(axis=1).sum()),
                    projected_native_maps=maps * support / len(n))
        for stat, pairs in (("delta", candidate - native),
                            ("retention", native * (candidate - .5))):
            means = pairs.mean(axis=1)
            sd = float(means.std(ddof=1))
            cell[stat] = dict(mean_pp=100 * float(means.mean()), map_sd=sd,
                              half_width_pp=100 * 1.96 * sd / math.sqrt(maps))
        result[name] = cell
    return result


def _rate(outcomes):
    passed = int(np.count_nonzero(outcomes == "PASS"))
    p = passed / len(outcomes)
    return dict(passes=passed, failures=int(np.count_nonzero(outcomes == "FAIL")),
                inconclusive=int(np.count_nonzero(outcomes == "INCONCLUSIVE")),
                pass_rate=p, mcse=math.sqrt(p * (1 - p) / len(outcomes)))


def _scenario(columns, reasons):
    marginal = {cell: dict(_rate(values), reasons=dict(reasons[cell]))
                for cell, values in columns.items()}
    joint = np.asarray([gates.joint(*panel) for panel in zip(*columns.values())])
    return dict(joint=_rate(joint), marginal=marginal)


def _simulate(pilot, *, panels, maps, block=16):
    counts = _bootstrap_counts(maps)
    estimates = {"/".join(key): _precision(data, maps) for key, data in pilot.items()}
    statuses = {s: {k: [] for k in estimates} for s in SCENARIOS}
    failures = {s: {k: Counter() for k in estimates} for s in SCENARIOS}
    for batch in _batches(pilot, panels, maps, block):
        for key, (n, variants) in batch.items():
            cell = "/".join(key)
            t = np.stack([variants[s] for s in SCENARIOS])
            for scenario, results in zip(SCENARIOS, _panel_checks(n, t, counts)):
                for rules in results:
                    statuses[scenario][cell].append(gates.joint(*rules.values()))
                    failures[scenario][cell].update(f"{k} {v}" for k, v in rules.items() if v != "PASS")

    outcomes = {s: {k: np.asarray(v) for k, v in statuses[s].items()} for s in SCENARIOS}
    scenarios = {s: _scenario(outcomes[s], failures[s]) for s in SCENARIOS}
    reasons = []
    if scenarios["competent"]["joint"]["pass_rate"] < POWER["min_joint_pass"]:
        reasons.append("competent joint power below target")
    individual = {}
    for cell, pilot_cell in estimates.items():
        # One cell changes. Reuse its exact 50% outcomes with all peers
        # still at 90%, aligned by panel. Never credit a peer's failure.
        single = _scenario({**outcomes["competent"], cell: outcomes["degraded"][cell]},
                           {**failures["competent"], cell: failures["degraded"][cell]})
        bad = single["marginal"][cell]
        single.update(non_pass_rate=(panels - bad["passes"]) / panels, mcse=bad["mcse"])
        individual[cell] = single
        if single["non_pass_rate"] < POWER["min_degraded_non_pass"]:
            reasons.append(f"{cell} degraded non-PASS below target")
        if scenarios["zero"]["marginal"][cell]["passes"]:
            raise ValueError(f"{cell} all-zero control passed")
        for name, endpoint in pilot_cell.items():
            if endpoint["projected_native_maps"] < gates.SPEC["confirmation"]["native_maps"]:
                reasons.append(f"{cell} sparse native {name} support")
    return dict(gates_sha256=gates.GATES_SHA256, panels=panels, panel_maps=maps,
                pilot_maps=next(iter(pilot.values())).shape[1], pilot=estimates,
                scenarios=scenarios, individual=individual, reasons=reasons,
                status="INCONCLUSIVE" if reasons else "PASS")


def estimate(rows, roster):
    """Locked pilot size and simulation design, excluding diagnostic X-R."""
    cells = gates._validate(rows, "pilot", roster)
    pilot = {key: gates.indicators(rows) for key, rows in cells.items()
             if key[1] in gates.SPEC["comparisons"]}
    return _simulate(pilot, panels=POWER["panels"], maps=gates.SPEC["confirmation"]["maps"])
