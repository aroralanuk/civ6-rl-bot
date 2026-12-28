"""Describe lost native military wins on Task 27's paired C fog panel.

Feed Audit.add to causes.verify_report as its observer. Only call result()
after verification succeeds. The reader authenticates runs, events, request
denominators and production margins. This observer never opens the archive.
"""

from collections import Counter

from . import causes, trajectories


_METRICS = ("cities", "growth", "spend", "power")
_STRIKES = ("attack", "ranged", "city_strike")
_KINDS = (*_STRIKES, "declare_war", "upgrade_unit", "move_to", "found_city",
          "buy", "buy_building", "buy_plot", "produce")
_PRODUCTION = ("advanced", "real.item_absent", "real.site_absent", "view.item_absent", "view.site_absent",
               "same_front", "repeat_city")


def _melee(row):
    cov = row["coverage"]
    requests = cov["requested"].get("attack", 0)
    if not requests:
        return "no_requests"
    return "fully_covered" if requests == cov["covered"].get("attack", 0) else "with_misses"


def _counts(rows):
    # Sparse witnesses are not a census of production or non-melee combat.
    coverage = {kind: [sum(r["coverage"][side].get(kind, 0) for r in rows)
                       for side in ("requested", "covered")] for kind in _KINDS}
    counters = Counter()
    for row in rows:
        counters.update(row["ttm_detail"]["counters"])
    production = {k: counters["production."+k] for k in _PRODUCTION}
    production["audited"] = coverage["produce"][0] - production["advanced"]
    # The joint table distinguishes a missing item from a missing site for
    # that item. Each audited request contributes to one cell.
    by_view = Counter()
    for cell, n in causes.totals(counters, "production.cross.").items():
        family, _, view, _ = cell.split(".")
        by_view[family, view] += n
    production["view_by_family"] = {
        family: [n, by_view[family, "item_absent"], by_view[family, "site_absent"]]
        for family, n in sorted(causes.totals(counters, "production.family.").items())}
    births = causes.totals(counters, "attack.miss_birth.")
    return dict(coverage=coverage, production=production,
                missed_melee_by_birth={k: n for k, n in sorted(births.items()) if n})


def _witnesses(chain):
    comparison = chain["comparison"]
    first = dict.fromkeys(("log", "request", "consequential", "sampled_uncovered_buy", "sampled_uncovered_produce",
                           "attack_turn", "missed_attack_turn"))
    toggle = None
    purchases = []
    for e in chain["events"]:
        status, turn = e["status"], e["turn"]
        if status == "native_first_log":
            native, menu = causes.fields(e)["entry"]
            first["log"] = dict(prefix=comparison["native_order_prefix"], turn=turn, N=native, M=menu)
        elif status == "counterfactual":
            before, after = causes.fields(e)["summary"]
            toggle = dict(gate=comparison["gate"], step=comparison["step"], turn=turn,
                          board_changed=comparison["terminal_board_changed"],
                          summary_changed=comparison["terminal_changed"],
                          winner_changed=before["winner"] != after["winner"],
                          verdict_changed=before["verdict"] != after["verdict"])
        elif status == "request":
            data = causes.fields(e)
            r = data["request"][1]
            for name, step in (("request", comparison["first"]), ("consequential", comparison["consequential"])):
                if r["step"] == step:
                    first[name] = dict(turn=turn, step=step, primary=r["primary"], action=e["action"],
                                       covered=r["legacy_covered"])
            if r["kind"] == "attack":
                if first["attack_turn"] is None:
                    first["attack_turn"] = turn
                if not r["legacy_covered"]:
                    if first["missed_attack_turn"] is None:
                        first["missed_attack_turn"] = turn
                    # Every melee request is retained. The second operand is
                    # the live actor's origin, which can be a different birth.
                    source = causes.fields(e, "units")["birth_source"][0]
                    if source is not None and source.get("kind") == "buy":
                        purchases.append((turn, r["step"]))
            if r["kind"] in ("buy", "produce") and not r["legacy_covered"]:
                name = "sampled_uncovered_" + r["kind"]
                if first[name] is None:
                    first[name] = dict(turn=turn, step=r["step"], primary=r["primary"])
                    # Advanced tails have no production probe.
                    if r["kind"] == "produce" and r["primary"] != "advanced":
                        probe = data["production"][1]
                        first[name].update({k: probe[k] for k in ("family", "real", "view")})
    return dict(first=first, toggle=toggle, purchases=purchases)


def _arm(row, arm):
    summary, detail = row[arm], row[arm+"_detail"]
    counters = detail["counters"]
    return dict(turn=summary["turn"], winner=summary["winner"], verdict=summary["verdict"],
                gold_milli=counters["teacher_gold_milli"], faith_milli=counters["teacher_faith_milli"],
                at_risk=[s["at_risk"] for s in detail["snapshots"]],
                terminal=[s["terminal"] for s in detail["snapshots"]],
                **{k: [s[k][0] for s in detail["snapshots"]] for k in _METRICS})


def _case(row, evidence):
    native, menu = _arm(row, "native"), _arm(row, "ttm")
    key = row["key"]
    snapshot = {k: next((h for h, n, m in zip(trajectories.HORIZONS, native[k], menu[k]) if n != m), None)
                for k in _METRICS}
    counts = _counts([row])
    causes.require(len(evidence["purchases"]) == counts["missed_melee_by_birth"].get("buy", 0),
                   "incomplete purchase-linked melee timing")
    end = native["turn"]
    timing = [dict(turn=turn, step=step, relative_to_native_end=(
        "before" if turn < end else "after" if turn > end else "same_turn"))
        for turn, step in evidence["purchases"]]
    return dict(seed=key["seed"], seat=key["seat"], melee=_melee(row), N=native, M=menu,
                first=dict(evidence["first"], snapshot=snapshot), toggle=evidence["toggle"],
                missed_purchase_attacks=timing, **counts)


def _group(rows):
    result = dict(pairs=len(rows), maps=len({r["key"]["seed"] for r in rows}),
                  M_verdicts=dict(Counter(str(r["ttm"]["verdict"]) for r in rows)), **_counts(rows))
    if not rows:
        return result
    horizons = trajectories.paired(rows)["horizons"]
    result["at_risk"] = {name: [h["at_risk"][arm] for h in horizons]
                         for name, arm in (("N", "native"), ("M", "ttm"), ("both", "both"))}
    for k in _METRICS:
        values = [h["metrics"][k] for h in horizons]
        # Compare unrounded teacher values within each game, even for seat 1.
        pairs = [[(r["native_detail"]["snapshots"][i][k][0], r["ttm_detail"]["snapshots"][i][k][0])
                  for r in rows] for i in range(len(horizons))]
        result[k] = dict(N=[v["native"][0] for v in values], M=[v["ttm"][0] for v in values],
                         M_lower=[sum(m < n for n, m in p) for p in pairs],
                         M_higher=[sum(m > n for n, m in p) for p in pairs])
    return result


def _counterexamples(cases):
    zero = [c for c in cases if c["melee"] != "with_misses"]

    def keys(group):
        return [[c["seed"], c["seat"]] for c in group]

    leads = [[c for c in zero if c["M"]["power"][i] > c["N"]["power"][i]]
             for i in range(len(trajectories.HORIZONS))]
    return dict(
        zero_misses_M_power_higher=[keys(group) for group in leads],
        zero_misses_M_power_higher_both_at_risk=[
            keys(c for c in group if c["N"]["at_risk"][i] and c["M"]["at_risk"][i])
            for i, group in enumerate(leads)],
        no_strike_requests=keys(c for c in zero if not any(c["coverage"][k][0] for k in _STRIKES)),
        all_strikes_covered_with_melee=keys(c for c in zero if c["melee"] == "fully_covered"
                                           and all(c["coverage"][k][0] == c["coverage"][k][1] for k in _STRIKES)))


class Audit:
    """Keep the fog outcomes and compact witnesses, never the event streams."""

    def __init__(self):
        self._rows = {}
        self._evidence = {}
        self._run = None

    def add(self, row, chain):
        key = row["key"]
        if not key["fog_honest"]:
            return
        name = causes.case(key)
        if self._run is None:
            self._run = row["run_sha256"]
        causes.require(name not in self._rows and causes.same(chain["key"], key)
                       and row["variant"] == chain["arm"] == "M" and row["executor"] == "L"
                       and self._run == row["run_sha256"] == chain["run_sha256"],
                       "duplicate, mixed or detached retention case")
        self._rows[name] = row
        if (row["native"]["verdict"] == 0) != (row["ttm"]["verdict"] == 0):
            self._evidence[name] = _witnesses(chain)

    def result(self):
        rows = [self._rows[key] for key in sorted(self._rows)]
        causes.check_keys(rows, causes.keys(fog_only=True))
        trajectories.terminal_milli(rows)  # Check both currency splits, including unselected pairs.
        native = [r for r in rows if r["native"]["verdict"] == 0]
        lost = [r for r in native if r["ttm"]["verdict"] != 0]
        replacement = [r for r in rows if r["native"]["verdict"] != 0 and r["ttm"]["verdict"] == 0]
        retained = len(native) - len(lost)
        groups = dict(all=_group(rows), lost=_group(lost),
                      zero_misses=_group([r for r in lost if _melee(r) != "with_misses"]))
        for label in ("no_requests", "fully_covered", "with_misses"):
            groups[label] = _group([r for r in lost if _melee(r) == label])

        def cases(subset):
            return [_case(r, self._evidence[causes.case(r["key"])]) for r in subset]

        missed = cases(lost)
        return dict(
            schema="task29.retention/1", run_sha256=self._run, horizons=list(trajectories.HORIZONS),
            panel=dict(pairs=len(rows), maps=groups["all"]["maps"], native_military=len(native),
                       menu_military=retained+len(replacement), lost=len(lost), retained=retained,
                       replacement=len(replacement)),
            groups=groups, cases=missed, replacements=cases(replacement), counterexamples=_counterexamples(missed),
            notes=[
                "C fog, Basic 250. N is native. M uses the legacy menu. Verdicts 0, 1, 2 and 4 mean military "
                "win, loss, cap draw and peaceful transfer. A loss alone does not establish a military capture. "
                "Winner is the CIVVIS seat or null.",
                "Cases are lost N military wins. The all group covers the panel. Other groups overlap within "
                "lost. Keys are [seed, seat] and seats share maps.",
                "Teacher values in horizon order. Group N and M are means including terminal carries. "
                "M_lower and M_higher count pairs. Risk includes the finishing turn. The separate terminal flag "
                "identifies a final state. First snapshot means first sampled gap.",
                "Missed purchase attacks compare M request turns to the paired N terminal turn. "
                "The two games can follow different histories. This ordering cannot establish causation.",
                "Growth is owned population. Spend combines purchase debits in thousandths of gold and faith. "
                "Only terminal counters separate currencies. They have different strategic values.",
                "Coverage is M [requested, legacy covered] over the entire game. Strikes here include only "
                "attack, ranged and city_strike. Zero requests give no evidence of execution.",
                "Production view_by_family lists [audited, item absent, site absent] for non-advanced M requests. "
                "Site absence means the typed item exists. "
                "Real, view and queue tests overlap. Requests do not measure builds or unique opportunities.",
                "Log entries are [seat, action]. First request and consequential change compare projected "
                "orders to M. Melee witnesses are complete. Buy and production witnesses are sampled. "
                "A null first event means no such witness was recorded.",
                "These outcome-selected, post-divergence comparisons cannot assign causes. N has no comparable "
                "request counts. Only the recorded M toggle tests one change at its own prefix.",
            ])

    def historical(self, index):
        """Join all 11 authenticated Task 24 arms before selecting any subgroup.

        Supply the full baseline.index_cases output after source verification.
        Keys in each win list are reusable across arms. A different win on
        the other seat or map cannot count as recovery of a lost victory.
        """
        from . import baseline

        rows = [self._rows[key] for key in sorted(self._rows)]
        causes.check_keys(rows, causes.keys(fog_only=True))
        expected = {(arm, row["key"]["seed"], row["key"]["seat"])
                    for arm in baseline.ARMS for row in rows}
        causes.require(index.keys() == expected, "different historical grid")
        groups = dict(all=[], lost=[], zero_misses=[], with_misses=[])
        for row in rows:
            seed, seat = row["key"]["seed"], row["key"]["seat"]
            for arm in baseline.ARMS:
                old = index[arm, seed, seat]
                causes.require(causes.same([old["condition"], old["seed"], old["seat"]], [arm, seed, seat]),
                               "different historical key")
                if arm in ("native", "control"):
                    causes.require(causes.same(old["ttm"], row["native"]), "different historical N or U")
                elif arm == "trace":
                    causes.require(causes.same(old["ttm"], row["ttm"])
                                   and causes.same(old["coverage"], row["coverage"]), "different historical M")
            groups["all"].append([seed, seat])
            if row["native"]["verdict"] == 0 and row["ttm"]["verdict"] != 0:
                groups["lost"].append([seed, seat])
                group = "with_misses" if _melee(row) == "with_misses" else "zero_misses"
                groups[group].append([seed, seat])

        def summarize(keys):
            arms = {}
            for arm in baseline.ARMS:
                outcomes = [(key, index[arm, key[0], key[1]]["ttm"]) for key in keys]
                arms[arm] = dict(board=[key for key, t in outcomes if t["winner"] == key[1]],
                                 military=[key for key, t in outcomes if t["verdict"] == 0])
            return dict(maps=len({s for s, _ in keys}), pairs=len(keys), keys=keys, arms=arms)

        return dict(schema="task29.historical-retention/1", run_sha256=self._run,
                    groups={name: summarize(keys) for name, keys in groups.items()})
