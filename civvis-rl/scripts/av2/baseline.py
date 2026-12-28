"""Task 24. Rebuild the pinned Task 16 CLI and replay C on dev, outside BASE.

From civvis-rl: python -m scripts.av2.baseline --base "$BASE_RL" --root "$OUT"
The old ZIP is optional reference data only. Never execute its contents.
"""

import argparse
import csv
import io
import json
import os
import platform
import re
import resource
import subprocess
import sys
import time
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

import numpy as np

from . import custody, gates
from .workers import worker_count

HERE = Path(__file__).resolve().parent
RL = HERE.parents[1]
SEEDS = range(10000, 10050)
FACTORS = ("control", "without_purchases", "menu_production", "sites_only", "queue_only", "substitute")
MENUS = ("trace", "units+buildings+trace", "units+buildings+policy+noauto+trace",
         "units+buildings+policy+noauto+routes+govs+land+formation+trace")
ARMS = ("native", *FACTORS, *MENUS)
ARCHIVE = Path("/tmp/ttm-why.JePfKXwh/diagnosis")
ARCHIVE_SHA = "7c54fc74fae908392bdd62fb63fed83613f6062f8ea351ddd43a5cc5c52d324d"
# Canonical structured witness from results/action_v2/reproduce-2e0f66d00ae4/manifest.json.
TRACE_EVENTS_SHA = "b7eb839a077842d8b747ad24e125c22a37c50e8903a945d27dce5a847192615a"
TRACE_SHA = "76e8571dfc7f757fdb823d9dbe6faa4fcb2d24785d07143325341ee7d0444370"
CSV_SHA = "825087a91f9589753fe9758932bbe540263a4b58bda206526f1a2b601af34d5c"
COUNTS_SHA = "89eebcc51dd3129565aaf9d9464d51812a147165a6a19209cadca673b7790133"
HISTORY_SHA = "a969d5d509ed6fb4ad84b79bf9e08ab84f9eec1afe78839dc0ce2589bb5805ea"
HISTORY_COMMIT = "dac37d07701601445a3973df41c94cad6af4458b"
HISTORY_BUILD = "529c497d6fd247f3"


def digest(data):
    return sha256(data).hexdigest()


def file_hash(path):
    with path.open("rb") as f:
        h = sha256()
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def write(path, data):
    with path.open("xb") as f:
        f.write(data)


def write_json(path, obj):
    write(path, json.dumps(obj, indent=2, sort_keys=True, allow_nan=False).encode() + b"\n")


def read_rows(path):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate JSON field")
        return obj

    def invalid(value):
        raise ValueError(f"nonfinite number {value}")

    rows = []
    with path.open("rb") as f:
        for line in f:
            if not line.endswith(b"\n"):
                raise ValueError(f"truncated record in {path}")
            rows.append(json.loads(line, object_pairs_hook=unique, parse_constant=invalid))
    return rows


def check_source(info, expected):
    if (info["head"] != expected or info["dirty"] or info["simulator_dirty"]
            or any(info[k] != custody.PIN for k in ("pin", "gitlink", "simulator"))):
        raise ValueError(f"wrong revision, pin or dirty source: {info}")


def source(rl, expected):
    repo = rl.parent
    sim = repo / "third_party/CIVVIS"

    def git(directory, *args):
        return subprocess.check_output(["git", "--no-optional-locks", "-C", directory, *args],
                                       text=True).strip()

    if (rl.name != "civvis-rl" or Path(git(repo, "rev-parse", "--show-toplevel")) != repo
            or Path(git(sim, "rev-parse", "--show-toplevel")) != sim):
        raise ValueError("expected independent repository and simulator checkouts")
    gitlink = git(repo, "ls-tree", "HEAD", "third_party/CIVVIS").split()
    if len(gitlink) != 4 or gitlink[:2] != ["160000", "commit"]:
        raise ValueError("missing simulator gitlink")
    status = ("status", "--porcelain", "--ignore-submodules=none", "--untracked-files=all")
    info = dict(head=git(repo, "rev-parse", "HEAD"), dirty=git(repo, *status),
                simulator=git(sim, "rev-parse", "HEAD"), simulator_dirty=git(sim, *status),
                pin=(repo / "manifests/civvis_pin.txt").read_text().strip(), gitlink=gitlink[2],
                cargo_lock=file_hash(rl / "Cargo.lock"), simulator_lock=file_hash(sim / "Cargo.lock"))
    check_source(info, expected)
    return info


def campaign(root):
    if any((root / name).is_symlink() for name in ("split.json", "ledger.jsonl", "exclusions.json")):
        raise ValueError("campaign inputs must be local files")
    # Ledger verifies the policy, evidence, allocation and history. Bind the
    # approved public roles here and stamp this run's exact split in the spec.
    ledger = custody.Ledger(root)
    roles = ledger.roster.document["roles"]
    if (digest(encode(roles)) != custody.POLICY["approved"]["development_roles_sha256"]
            or ledger.roster.document["confirmation"] != {"state": "HOLD", "digest": None}
            or roles["dev"] != list(SEEDS)):
        raise ValueError("unregistered Task 24 allocation")
    for seed in SEEDS:
        ledger.roster.authorize("dev", seed)
    ledger.reconcile()
    return ledger


def uses(seeds, arm):
    seeds = list(seeds)
    if (not seeds or seeds != sorted(set(seeds))
            or any(type(seed) is not int or seed not in SEEDS for seed in seeds)):
        raise ValueError("expected ordered unique C dev maps")
    if arm == "turn137" and seeds == [10028]:
        count = 1
    elif arm == "legacy":
        count = 8  # Both modes x both seats x native and menu.
    elif arm in ARMS[1:]:
        count = 2
    else:
        raise ValueError("invalid physical start")
    return [custody.Use("dev", s) for s in seeds for _ in range(count)]


def archive(folder):
    path = folder.parent / "ttm-diagnosis.zip"
    if not path.exists() and not folder.exists():
        return None
    if not path.is_file() or not folder.is_dir():
        raise ValueError("missing or mismatched diagnosis archive")
    data = path.read_bytes()
    if digest(data) != ARCHIVE_SHA:
        raise ValueError("mismatched diagnosis archive")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = {"diagnosis/" + p.name for p in folder.iterdir()}
        if len(z.namelist()) != 16 or set(z.namelist()) != names:
            raise ValueError("unexpected archive members")
        for name in names:
            p = folder / Path(name).name
            if p.is_symlink() or not p.is_file() or z.read(name) != p.read_bytes():
                raise ValueError(f"mismatched archive member {name}")
    return data


def valid_key(row):
    return (type(row["seed"]) is int and row["seed"] in SEEDS
            and type(row["seat"]) is int and row["seat"] in (0, 1))


def validate_summary(value, seat):
    gates._validate_arm(value, seat, 250, "C")
    # The archived C study has no stall verdicts and serializes power as f64.
    if value["verdict"] > 4 or any(type(v) is not float for v in value["power"]):
        raise ValueError(f"invalid legacy outcome {value}")


def index_pairs(rows, *, historical=False, seeds=SEEDS):
    expected = {(s, i, fog) for s in seeds for i in (0, 1) for fog in (False, True)}
    result = {}
    build = HISTORY_BUILD if historical else (rows[0]["build"] if rows else "")
    header = dict(contract="civvis-rl/2", opp="Basic", max_turns=250, replicate=0,
                  civvis_commit=custody.PIN, repo_commit=HISTORY_COMMIT if historical else custody.BASE,
                  build=build)
    if not re.fullmatch("[0-9a-f]{16}", build):
        raise ValueError("missing legacy CLI build")
    for row in rows:
        key = row["seed"], row["seat"], row["fog_honest"]
        meta = {k: v for k, v in row.items()
                if k not in ("seed", "seat", "fog_honest", "native", "ttm", "coverage")}
        if (not valid_key(row) or type(key[2]) is not bool or encode(meta) != encode(header)
                or key in result or key not in expected):
            raise ValueError(f"invalid legacy key or provenance {key}")
        validate_summary(row["native"], row["seat"])
        validate_summary(row["ttm"], row["seat"])
        if set(row["coverage"]) != {"requested", "covered", "produce", "move_to_progress",
                                    "refusals", "decisions", "turns", "capture_fallbacks"}:
            raise ValueError("incomplete legacy coverage")
        result[key] = row
    if result.keys() != expected:
        raise ValueError("incomplete C sweep")
    return result


def index_cases(rows):
    result = {}
    for row in rows:
        key = row["condition"], row["seed"], row["seat"]
        if not valid_key(row) or key[0] not in ARMS or key in result:
            raise ValueError(f"unregistered or duplicate case {key}")
        validate_summary(row["ttm"], row["seat"])
        result[key] = row
    if len(result) != len(ARMS) * len(SEEDS) * 2:
        raise ValueError("incomplete fog matrix")
    return result


def differences(expected, actual, field=""):
    """No rounding, tolerance, truthy coercion, field projection or dropped tails."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        return [delta for k in sorted(expected.keys() | actual.keys())
                for delta in differences(expected.get(k, "<missing>"), actual.get(k, "<missing>"),
                                         f"{field}.{k}" if field else k)]
    if isinstance(expected, list) and isinstance(actual, list) and len(expected) == len(actual):
        return [delta for i, (a, b) in enumerate(zip(expected, actual))
                for delta in differences(a, b, f"{field}[{i}]")]
    if type(expected) == type(actual) and expected == actual:
        return []
    return [dict(field=field, expected=expected, actual=actual)]


def control_deltas(native, control):
    expected = dict(ttm=native, refused=0, skipped=0, substitutions=0)
    return differences(expected, {k: control[k] for k in expected})


def trace_deltas(off, on, events):
    changes = differences(off, on)
    for i, event in enumerate(events):
        changes.extend(differences(dict(seed=10028, seat=1, turn=137),
                                   {k: event[k] for k in ("seed", "seat", "turn")}, f"events[{i}]"))
    lines = "".join(e["line"] + "\n" for e in events).encode()
    structured = b"".join(encode(event) + b"\n" for event in events)
    changes.extend(differences(TRACE_EVENTS_SHA, digest(structured), "turn137.jsonl"))
    return changes + differences(TRACE_SHA, digest(lines), "turn-137.txt")


def historical_csv(groups):
    """Match the archived export, including intentionally empty control cells."""
    buf = io.StringIO(newline="")
    out = csv.writer(buf)
    out.writerow("condition seed seat winner verdict turn teacher_score teacher_cities teacher_power "
                 "attack_requested attack_executed attack_missing_actor ranged_requested "
                 "ranged_executed ranged_missing_actor orders_skipped_control orders_refused_control "
                 "alternative_site_attempts".split())
    for arm, rows in groups.items():
        for row in rows:
            t = row["ttm"]
            fields = []
            for kind in ("attack", "ranged"):
                if arm in MENUS:
                    cov = row["coverage"]
                    fields.extend([cov["requested"].get(kind, 0), cov["covered"].get(kind, 0),
                                   row["diagnostic"]["why"].get(kind + ":unit_missing", 0)])
                else:
                    fields.extend([""] * 3)
            out.writerow([arm, row["seed"], row["seat"], "draw" if t["winner"] is None else t["winner"],
                          t["verdict"], t["turn"], t["score"][0], t["cities"][0], t["power"][0],
                          *fields, row["skipped"] if arm in FACTORS[1:] else "",
                          row.get("refused", ""), row["substitutions"] if arm in FACTORS[3:] else ""])
    return buf.getvalue().encode()


def wins(rows):
    return np.array([row["ttm"]["winner"] == row["seat"] for row in rows], dtype=int)


def interval(rows, reference):
    diff = (wins(rows) - wins(reference)).reshape((50, 2)).sum(axis=1)
    draws = np.random.default_rng(0).choice(diff, (10000, 50)).sum(axis=1)
    return tuple(float(x) for x in (diff.sum(), *np.quantile(draws, [.025, .975])))


def historical_counts(groups):
    """Recompute the exploratory map-paired summaries without executing archived code."""
    buf = io.StringIO()

    def line(*args):
        print(*args, file=buf)

    for arm in ARMS[1:]:
        rows = groups[arm]
        verdicts = Counter(r["ttm"]["verdict"] for r in rows)
        line(arm, wins(rows).sum(), "wins / 100", verdicts[0], "military", verdicts[1],
             "military-loss verdicts", verdicts[2], "turn-cap verdicts")
        line("CIVVIS opponent wins", sum(r["ttm"]["winner"] == 1 - r["seat"] for r in rows),
             "no winner", sum(r["ttm"]["winner"] is None for r in rows))
        line("Delta (pp), map-clustered interval vs native", interval(rows, groups["native"]),
             "vs original", interval(rows, groups["trace"]))
        if arm in FACTORS:
            line("Total orders", sum(r["orders"] for r in rows), "skipped",
                 sum(r["skipped"] for r in rows), "refused", sum(r["refused"] for r in rows))
            if arm == "substitute":
                line("Alternative site attempts", sum(r["substitutions"] for r in rows))
            line("Exact native summary matches",
                 sum(r["ttm"] == n["ttm"] for r, n in zip(rows, groups["native"])))
        else:
            req, cov, why = Counter(), Counter(), Counter()
            for row in rows:
                req.update(row["coverage"]["requested"])
                cov.update(row["coverage"]["covered"])
                why.update(row["diagnostic"]["why"])
            line("Missing actor on missed melee", why["attack:unit_missing"], "of",
                 req["attack"] - cov["attack"], "ranged", why["ranged:unit_missing"], "of",
                 req["ranged"] - cov["ranged"], "past 512",
                 sum(v for k, v in why.items() if k.endswith(":past_k")))
            kinds = ("attack", "ranged", "buy", "buy_building", "government", "move", "move_to",
                     "produce", "trade_route")
            line("Executed / requested", ", ".join(f"{k} {cov[k]}/{req[k]}" for k in kinds))
            line("Reached 64 orders", sum(r["diagnostic"]["atcap"] for r in rows), "of",
                 sum(r["coverage"]["turns"] for r in rows), "turns")
            line("Score, cities, power",
                 *(round(sum(r["ttm"][k][0] for r in rows) / 100, 2) for k in ("score", "cities", "power")))
        line()
    return buf.getvalue().encode()


def compare(pairs, history, cases, on, events):
    """Compare every legacy result and coverage field, for both teacher modes."""
    deltas = []
    totals = Counter()

    def check(label, key, changes):
        if not changes:
            totals[label] += 1
        deltas.extend(dict(comparison=label, key=key, **d) for d in changes)

    for key, row in sorted(pairs.items()):
        seed, seat, fog = key
        mode = "fog" if fog else "omniscient"
        for arm in ("native", "ttm", "coverage"):
            check(f"{mode} {arm}", key, differences(history[key][arm], row[arm], arm))
        if fog:
            u = cases["control", seed, seat]
            check("N=U", key, control_deltas(row["native"], u))
            m = cases["trace", seed, seat]
            for field in ("ttm", "coverage"):
                check(f"M {field}", key, differences(row[field], m[field], field))
    check("trace on/off and witness", (10028, 1), trace_deltas(cases["trace", 10028, 1], on, events))
    return totals, deltas


def archive_checks(out, groups, events, data):
    products = {"games.csv": (historical_csv(groups), CSV_SHA),
                "counts.txt": (historical_counts(groups), COUNTS_SHA),
                "turn-137.txt": ("".join(e["line"] + "\n" for e in events).encode(), TRACE_SHA)}
    deltas = []
    for name, (content, expected) in products.items():
        write(out / name, content)
        if digest(content) == expected:
            continue
        deltas.append(dict(comparison="archive", key=name, field="sha256",
                           expected=expected, actual=digest(content)))
        if data:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                old = z.read("diagnosis/" + name).decode().splitlines()
            new = content.decode().splitlines()
            for i in range(max(len(old), len(new))):
                if old[i:i+1] != new[i:i+1]:
                    deltas.append(dict(comparison="archive", key=name, field=f"line {i+1}",
                                       expected=old[i:i+1], actual=new[i:i+1]))
    return deltas


def report(out, groups, totals, deltas, spec, events, timings):
    state = "HOLD" if deltas else "PASS"
    lines = [
        "# Task 24 · C BasicAI 250", "",
        f"**Diagnostic {state}. Confirmation HOLD.** Both seats on dev 10000–10049. "
        "All eleven conditions use the fog-aware teacher. The independent legacy CLI also runs omniscient.",
        "", f"BASE `{custody.BASE}` · simulator `{custody.PIN}` · driver `{spec['driver']['head']}`.",
        "", "## Exact comparisons", "",
        f"The legacy recording at `{HISTORY_COMMIT}` used executable `{HISTORY_BUILD}`. "
        f"The new BASE executable identifies itself as `{spec['cli_build']}`. "
        "Only the source and executable identities are expected to differ. "
        "Each summary includes winner, turn, verdict and both players’ score, cities and power in teacher-first order. "
        "Coverage includes all requested tails, refusal payloads and fallback counts.", "",
        "| Compared rows | Summary matches | Coverage matches |", "|---|---:|---:|",
    ]
    for mode in ("fog", "omniscient"):
        lines.append(f"| Historical vs BASE, {mode} N | {totals[mode+' native']}/100 | — |")
        lines.append(f"| Historical vs BASE, {mode} M | {totals[mode+' ttm']}/100 | {totals[mode+' coverage']}/100 |")
    lines.extend([f"| BASE vs standalone M | {totals['M ttm']}/100 | {totals['M coverage']}/100 |",
                  f"| BASE N vs unrestricted log U, including zero skips and refusals | {totals['N=U']}/100 | — |",
                  "", "## Paired fog outcomes", "",
                  "| Condition | Wins | Military wins | Military losses | No winner | Δ wins vs N (pp) |",
                  "|---|---:|---:|---:|---:|---:|"])
    for label, rows in groups.items():
        verdicts = Counter(r["ttm"]["verdict"] for r in rows)
        no_winner = sum(r["ttm"]["winner"] is None for r in rows)
        count = int(wins(rows).sum())
        lines.append(f"| {label} | {count} | {verdicts[0]} | {verdicts[1]} | {no_winner} | "
                     f"{count - int(wins(groups['native']).sum()):+} |")
    lines.extend(["", "| Full-log condition | Orders | Skips | Refusals | Substitution attempts |",
                  "|---|---:|---:|---:|---:|"])
    for arm in FACTORS:
        lines.append(f"| {arm} | " + " | ".join(str(sum(r[k] for r in groups[arm]))
                     for k in ("orders", "skipped", "refused", "substitutions")) + " |")
    lines.extend(["", "## Archive and tracing", "",
                  "The exploratory ZIP targeted 503c2733a2a1504a6b59f2f9200f5f05d9842d25. "
                  + ("Its checksum and all 16 unpacked members matched." if spec["archive_sha256"]
                     else "The optional archive was absent. Published content digests were used."),
                  "The derived CSV, counts including map bootstrap intervals, and nine trace lines "
                  "are checked against frozen byte digests. Any differences are listed below.", "",
                  f"Map 10028, seat 1, turn 137 produced {len(events)} trace entries. "
                  f"Trace on/off and archived text matched in {totals['trace on/off and witness']}/1 checks. "
                  "The check includes the decision menus, choices, final gameplay and log hashes, outcomes and coverage. "
                  "The projected purchases come from a cloned log replay. No diagnostic probe guided a decision.",
                  ""])
    lines.extend(f"- `{e['line']}`" for e in events)
    lines.extend(["", "These paired dev results test final summaries. They cannot establish trajectory equality, "
                  "assign causality to the government difference or certify an unseen-map win rate. "
                  "The sites-only arm checks all item membership. Refused follow-up orders remain in the denominator.",
                  "", "## Runtime", "",
                  f"Pilot forecast for remaining games was {timings['forecast_seconds']:.1f} s at {spec['workers']} workers. "
                  f"The sweep used {timings['games']['cpu_seconds']:.1f} CPU s in {timings['games']['wall_seconds']:.1f} wall s. "
                  "Timings are for this diagnostic allocation only.", "", "## Deviations", ""])
    if deltas:
        lines.extend(["| Comparison | Key | Field | Expected | Observed |", "|---|---|---|---|---|"])
        for d in deltas:
            lines.append("| " + " | ".join(f"`{json.dumps(d[k])}`" for k in
                         ("comparison", "key", "field", "expected", "actual")) + " |")
    else:
        lines.append("No unexplained differences. The expected build and revision changes are recorded above.")
    write(out / "deltas.md", ("\n".join(lines) + "\n").encode())


def clock():
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    return time.monotonic(), time.process_time() + children.ru_utime + children.ru_stime


def elapsed(start):
    wall, cpu = clock()
    return {"wall_seconds": wall - start[0], "cpu_seconds": cpu - start[1]}


def build(base, out, env, spec):
    """Use the archive's linkable release rlibs, in a fresh target outside both checkouts."""
    src = out / "src"
    src.mkdir()
    files = [HERE / f"baseline_{name}.rs" for name in ("control", "factors", "menu")]
    files.extend([base / "crates/domination/src/menu/order.rs", Path(__file__).resolve(),
                  HERE / "workers.py", HERE / "custody.py", HERE / "legacy_seeds.py", HERE / "allocations.json",
                  HERE / "gates.py", HERE / "gates.json", HERE.parent / "ttm_stats.py"])
    for path in files:
        write(src / path.name, path.read_bytes())
    spec["source_sha256"] = {p.name: file_hash(p) for p in src.iterdir()}
    target = out / "target"
    target.mkdir()
    flags = dict(CARGO_TARGET_DIR=str(target), CARGO_BUILD_JOBS=str(spec["jobs"]),
                 CARGO_PROFILE_RELEASE_LTO="false", CARGO_PROFILE_RELEASE_CODEGEN_UNITS="16",
                 RAYON_NUM_THREADS="1", GIT_OPTIONAL_LOCKS="0")
    env.update(flags)
    spec["environment"] = flags
    spec["rustc"] = subprocess.check_output(["rustc", "-Vv"], cwd=base, env=env, text=True)
    spec["cargo"] = subprocess.check_output(["cargo", "-V"], cwd=base, env=env, text=True).strip()
    if not spec["rustc"].startswith("rustc 1.97.1 ") or not spec["cargo"].startswith("cargo 1.97.1 "):
        raise ValueError("expected pinned Rust 1.97.1")
    spec["cargo_command"] = ["cargo", "build", "--locked", "--release", "-p", "civvis-ttm"]
    subprocess.run(spec["cargo_command"], cwd=base, env=env, check=True)
    deps = target / "release/deps"
    rustc = ["rustc", "--edition=2021", "-C", "opt-level=3", "-C", "codegen-units=1",
             "-L", f"dependency={deps}"]
    spec["rlib_sha256"] = {}
    for lib in ("civvis", "civvis_domination", "civvis_env", "serde", "serde_json"):
        [path] = deps.glob(f"lib{lib}-*.rlib")
        spec["rlib_sha256"][path.name] = file_hash(path)
        rustc.extend(["--extern", f"{lib}={path}"])
    driver = out / "baseline-control"
    cli = target / "release/civvis-ttm"
    spec["rustc_command"] = rustc + [str(src / "baseline_control.rs"), "-o", str(driver)]
    subprocess.run(spec["rustc_command"], cwd=base, env=env, check=True)
    spec["binary_sha256"] = {str(p.relative_to(out)): file_hash(p) for p in (cli, driver)}
    return cli, driver


def verify_inputs(base, out, spec):
    if (source(base, custody.BASE) != spec["base"]
            or source(RL, spec["driver"]["head"]) != spec["driver"]
            or file_hash(out.parent / "split.json") != spec["split_sha256"]
            or file_hash(out.parent / "exclusions.json") != spec["exclusions_sha256"]
            or any(file_hash(out / p) != h for p, h in spec["binary_sha256"].items())
            or any(file_hash(out / "src" / p) != h for p, h in spec["source_sha256"].items())):
        raise ValueError("campaign inputs or executables changed")


class Sweep:
    """Couple every fresh shard to a reservation and independently observed uses."""

    def __init__(self, out, env, spec, ledger, cli, driver):
        self.out, self.env, self.spec = out, env, spec
        self.ledger, self.cli, self.driver = ledger, cli, driver
        self.workers = spec["workers"]
        self.shards = out / "shards"
        self.shards.mkdir()
        self.pilot = [10028]
        self.rest = [s for s in SEEDS if s not in self.pilot]

    def legacy(self, pilot):
        seeds = self.pilot if pilot else self.rest
        label = "pilot" if pilot else "ttm_basic_t250"
        key = f"baseline/legacy/{label}"
        cache = list(self.shards.glob("*/*"))
        if pilot:
            if cache:
                raise ValueError("legacy shards must start empty")
        elif (len(cache) != 1 or cache[0].name != "10028.jsonl"
              or cache[0].read_bytes() != (self.out / "pilot.jsonl").read_bytes()):
            raise ValueError("unexpected shard before pilot reuse")
        cmd = [str(self.cli), "--both-orders", "--workers", str(self.workers),
               "--shards", str(self.shards), "--opp", "basic", "--max-turns", "250",
               "--seeds", "10028..10029" if pilot else "10000..10050"]
        self.spec[label + "_command"] = cmd
        self.ledger.reserve(key, uses(seeds, "legacy"))
        p = self.out / (label + ".jsonl")
        with p.open("xb") as f:
            run = subprocess.run(cmd, cwd=self.out, env=self.env, stdout=f, stderr=subprocess.PIPE, check=True)
        write(self.out / (label + ".log"), run.stderr)
        status = run.stderr.decode().splitlines()
        expected = [f"seed {s} complete" for s in seeds] + ([] if pilot else ["seed 10028 resumed"])
        if sorted(status) != sorted(expected):
            raise ValueError(f"unexpected legacy shard reuse {status}")
        pairs = index_pairs(read_rows(p), seeds=self.pilot if pilot else SEEDS)
        actual = [custody.Use("dev", s) for s, _, _ in pairs if s in seeds for _ in range(2)]
        self.ledger.actual(key, actual)
        if pilot:
            self.spec["cli_build"] = pairs[10028, 1, True]["build"]
        elif pairs[10028, 1, True]["build"] != self.spec["cli_build"]:
            raise ValueError("mixed CLI builds")
        return pairs

    def play(self, job):
        arm, seed, detail = job
        rows = []
        for seat in ([1] if detail else [0, 1]):
            self.ledger.roster.authorize("dev", seed)
            command = [str(self.driver), arm, str(seed), str(seat), "on" if detail else "off"]
            run = subprocess.run(command, cwd=self.out, env=self.env, capture_output=True)
            if run.returncode or (run.stderr and not detail):
                raise ValueError(f"driver failed {command}: {run.stderr.decode()}")
            if detail:
                write(self.out / "turn137.jsonl", run.stderr)
            if not run.stdout.endswith(b"\n") or len(run.stdout.splitlines()) != 1:
                raise ValueError("driver must report one row per start")
            row = json.loads(run.stdout)
            if not valid_key(row) or (row["condition"], row["seed"], row["seat"]) != (arm, seed, seat):
                raise ValueError("unexpected physical game key")
            validate_summary(row["ttm"], seat)
            rows.append(row)
        subdir = self.out / "driver" / ("turn137" if detail else arm)
        subdir.mkdir(parents=True, exist_ok=True)
        write(subdir / f"{seed}.jsonl", b"".join(encode(r) + b"\n" for r in rows))
        return rows

    def batch(self, name, jobs):
        key = f"baseline/{name}"
        starts = [use for arm, seed, detail in jobs for use in uses([seed], "turn137" if detail else arm)]
        self.ledger.reserve(key, starts)
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            rows = [r for block in pool.map(self.play, jobs) for r in block]
        self.ledger.actual(key, [custody.Use("dev", r["seed"]) for r in rows])
        return rows

    def run(self, timings):
        game_start = clock()
        print("Pilot on dev 10028, both seats and all arms", flush=True)
        self.legacy(True)
        timings["pilot_cli"] = elapsed(game_start)
        start = clock()
        rows = self.batch("pilot", [(arm, 10028, False) for arm in ARMS[1:]])
        timings["pilot_driver"] = elapsed(start)
        start = clock()
        [on] = self.batch("turn137", [("trace", 10028, True)])
        timings["trace_on"] = elapsed(start)
        # 8 CLI games and 20 standalone games per map. Trace-on is once only.
        seconds = timings["pilot_cli"]["cpu_seconds"] + timings["pilot_driver"]["cpu_seconds"]
        timings["forecast_seconds"] = len(self.rest) * seconds / self.workers
        timings["pilot_starts"] = 29
        timings["remaining_starts"] = len(self.rest) * 28
        write_json(self.out / "pilot.json", timings)
        print(f"Pilot complete. Remaining forecast {timings['forecast_seconds']:.1f}s at "
              f"{self.workers} workers for {timings['remaining_starts']} starts", flush=True)
        start = clock()
        pairs = self.legacy(False)
        timings["legacy_remaining"] = elapsed(start)
        print("Legacy CLI complete, reused one map", flush=True)
        for arm in ARMS[1:]:
            start = clock()
            rows.extend(self.batch(arm, [(arm, s, False) for s in self.rest]))
            timings[arm] = elapsed(start)
            print(f"{arm} complete in {timings[arm]['wall_seconds']:.1f}s", flush=True)
        timings["games"] = elapsed(game_start)
        self.ledger.reconcile()
        rows.extend(dict(condition="native", seed=s, seat=i, ttm=p["native"])
                    for (s, i, fog), p in pairs.items() if fog)
        return pairs, index_cases(rows), on


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--archive", type=Path, help="optional unpacked diagnosis directory beside its ZIP")
    args = parser.parse_args()
    start = clock()
    workers = worker_count()
    jobs = int(os.environ.get("CARGO_BUILD_JOBS", "1"))
    if not 1 <= jobs <= 3:
        raise ValueError("Task 24 booking permits 1–4 workers and 1–3 Cargo jobs")
    if any(k.startswith(("CIVVIS_", "CARGO_PROFILE_", "CARGO_TARGET_", "CARGO_BUILD_RUST"))
           or k in ("RUSTC", "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER", "RUSTFLAGS",
                    "CARGO_ENCODED_RUSTFLAGS", "CARGO_BUILD_TARGET", "RUSTUP_TOOLCHAIN")
           for k in os.environ if k != "CARGO_TARGET_DIR"):  # build() always overrides this path.
        raise ValueError("unset simulator and compiler overrides")
    if not args.base.is_absolute():
        raise ValueError("absolute BASE_RL required")
    base, root = args.base.resolve(strict=True), args.root.resolve(strict=True)
    if base == RL or root.is_relative_to(base.parent) or root.is_relative_to(RL.parent):
        raise ValueError("use independent BASE and external run root")
    out = root / "baseline"
    if out.exists():
        raise FileExistsError("immutable attempt already present")
    ledger = campaign(root)
    data = archive(args.archive or ARCHIVE)
    if args.archive and not data:
        raise ValueError("specified archive missing")
    history_path = base / "results/ttm_basic_t250.jsonl"
    if file_hash(history_path) != HISTORY_SHA:
        raise ValueError("changed historical C recording")
    history = index_pairs(read_rows(history_path), historical=True)
    head = subprocess.check_output(["git", "-C", RL, "rev-parse", "HEAD"], text=True).strip()
    subprocess.run(["git", "-C", RL, "merge-base", "--is-ancestor", custody.BASE, head], check=True)
    spec = dict(schema="av2.baseline/1", run_id=root.name, workers=workers, jobs=jobs,
                base=source(base, custody.BASE), driver=source(RL, head), base_path=str(base),
                platform=platform.platform(), host=platform.node(), python=sys.version,
                numpy=np.__version__, argv=sys.argv, split_sha256=ledger.roster.split_hash,
                exclusions_sha256=file_hash(root / "exclusions.json"), history_sha256=HISTORY_SHA,
                history_commit=HISTORY_COMMIT, history_build=HISTORY_BUILD,
                ledger_before_sha256=file_hash(ledger.path), archive_sha256=digest(data) if data else None,
                archive_checks={"games.csv": CSV_SHA, "counts.txt": COUNTS_SHA, "turn-137.txt": TRACE_SHA,
                                "turn137.jsonl": TRACE_EVENTS_SHA},
                driver_command=["baseline-control", "CONDITION", "SEED", "SEAT", "off|on"],
                settings=dict(study="C", contract="civvis-rl/2", profile="domination", executor="L",
                              maps=list(SEEDS), conditions=ARMS, seats=[0, 1], opponent="Basic",
                              free_cities="Basic", teacher="Advanced", max_turns=250, salt=0,
                              replicate=0, order_cap=64, k_max=512, max_decisions=0,
                              fog_memory=True, war_ledger=False, threads_per_game=1,
                              cli_fog=[False, True], driver_fog=[True], trace_on=[10028, 1]))
    out.mkdir()
    if data:
        write(out / "ttm-diagnosis.zip", data)
    env = os.environ.copy()
    build_start = clock()
    cli, driver = build(base, out, env, spec)
    timings = {"build": elapsed(build_start)}
    verify_inputs(base, out, spec)
    write_json(out / "compiled.json", spec)
    pairs, cases, on = Sweep(out, env, spec, ledger, cli, driver).run(timings)
    verify_inputs(base, out, spec)
    events = read_rows(out / "turn137.jsonl")
    rules = {r["rules_fingerprint"] for k, r in cases.items() if k[0] != "native"}
    if len(rules) != 1 or not next(iter(rules)):
        raise ValueError("mixed rules fingerprints")
    spec["rules_fingerprint"] = next(iter(rules))
    run_sha = digest(encode(spec))
    groups = {arm: [cases[arm, s, i] for s in SEEDS for i in (0, 1)] for arm in ARMS}
    write(out / "cases.jsonl", b"".join(
        encode(dict(cases[arm, s, i], run_sha256=run_sha, fog_honest=True, study="C",
                    max_turns=250, opp="Basic", free_cities="Basic", replicate=0, salt=0)) + b"\n"
        for s in SEEDS for i in (0, 1) for arm in ARMS))
    totals, deltas = compare(pairs, history, cases, on, events)
    deltas.extend(archive_checks(out, groups, events, data))
    report(out, groups, totals, deltas, spec, events, timings)
    timings["total"] = elapsed(start)
    files = ["cases.jsonl", "deltas.md", "turn137.jsonl", "games.csv", "counts.txt", "turn-137.txt",
             "ttm_basic_t250.jsonl", "pilot.json", "compiled.json", "driver/turn137/10028.jsonl"]
    manifest = dict(spec=spec, run_sha256=run_sha, timings=timings,
                    ledger_after_sha256=file_hash(ledger.path), starts=29 + 49 * 28,
                    ledger_reconciled=True, confirmation="HOLD", matches=totals,
                    deviations=deltas, diagnostic="HOLD" if deltas else "PASS",
                    outputs_sha256={name: file_hash(out / name) for name in files})
    write_json(out / "build.json", manifest)
    print(json.dumps({k: manifest[k] for k in ("diagnostic", "matches", "timings", "outputs_sha256")},
                     indent=2), flush=True)
    if deltas:
        sys.exit(f"diagnostic HOLD, see {out / 'deltas.md'}")


if __name__ == "__main__":
    main()
