"""Build reviewed AV2 commits in a persistent, private local clone. No games on build."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

SIM = Path("third_party/CIVVIS")
PIN = Path("manifests/civvis_pin.txt")
TESTS = ("av2_protocol", "av2_causes", "av2_executor", "av2_native_paths")
INTERVENTIONS = TESTS + ("av2_faith_attack", "av2_screen_controls", "av2_refresh",
                         "av2_menu_trials", "av2_replay_pairs")
PROBE = "av2_causes_probe"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def git(repo, *args):
    return subprocess.check_output(
        ["git", "--no-optional-locks", "-C", repo, *args], text=True
    ).strip()


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def clean(src):
    for directory in (src, src / SIM):
        require(git(directory, "rev-parse", "--show-toplevel") == str(directory),
                f"missing independent checkout at {directory}")
        require(not git(directory, "status", "--porcelain", "--ignore-submodules=none", "-uall"),
                f"dirty checkout, leaving it untouched: {directory}")


def check_revision(src, revision, pin):
    require(git(src, "rev-parse", "HEAD") == revision, "build slot moved to another revision")
    require(git(src, "rev-parse", f"HEAD:{SIM}") == pin == git(src / SIM, "rev-parse", "HEAD")
            and (src / PIN).read_text().strip() == pin, "CIVVIS pin mismatch")
    clean(src)


def prepare(repo, primary, src, revision, pin):
    # Preserve the checkout path and mtimes of unchanged dependencies across commits.
    if src.exists():
        clean(src)
        require(git(src, "rev-parse", f"HEAD:{SIM}") == pin, "unexpected cached gitlink")
        if git(src, "rev-parse", "HEAD") != revision:
            git(src, "fetch", "-q", "--no-tags", "--no-auto-maintenance", repo, revision)
            git(src, "checkout", "-q", "--detach", "--no-recurse-submodules", revision)
    else:
        require((primary / PIN).read_text().strip() == pin and
                (primary / ".gitmodules").read_text().strip() == git(repo, "show", revision + ":.gitmodules"),
                "prepare this pin in the primary checkout first")
        with tempfile.TemporaryDirectory(dir=src.parent) as tmp:
            clone = Path(tmp) / "source"
            git(repo, "clone", "-q", "--local", "--no-checkout", repo, clone)
            git(clone, "checkout", "-q", "--detach", "--no-recurse-submodules", revision)
            subprocess.run(["bash", primary / "civvis-rl/scripts/fetch_civvis.sh", clone / SIM],
                           env=dict(os.environ, CIVVIS_SKIP_REPORTS="1", GIT_ALLOW_PROTOCOL="file"),
                           check=True, stdout=sys.stderr)
            check_revision(clone, revision, pin)
            clone.rename(src)
    check_revision(src, revision, pin)


def artifacts(log, rl, target, tests, release):
    # A successful Cargo exit alone does not prove a pre-existing binary belongs
    # to this invocation. In particular, an example test harness is not a probe.
    expected = {name: "test" for name in tests}
    if release:
        expected.update({"v2lab": "bin", PROBE: "example"})
    found = {}
    records = [json.loads(line) for line in log.read_text().splitlines()]
    require(records and records[-1] == {"reason": "build-finished", "success": True},
            "incomplete Cargo output")
    for row in records:
        if row["reason"] != "compiler-artifact":
            continue
        name = row["target"]["name"]
        if name not in expected:
            continue
        kind = expected[name]
        binary = Path(row["executable"])
        folder = {"test": "deps", "example": "examples", "bin": ""}[kind]
        suffix = r"-[0-9a-f]+" if kind == "test" else ""
        require(name not in found and row["target"]["kind"] == [kind]
                and row["profile"]["test"] is (kind == "test")
                and row["features"] == ["v2-lab"]
                and row["manifest_path"] == str(rl / "tools/ttm/Cargo.toml")
                and str(binary) in row["filenames"] and binary.parent == target / folder
                and re.fullmatch(name + suffix, binary.name) and binary.resolve() == binary
                and binary.is_file() and os.access(binary, os.X_OK),
                f"unexpected Cargo artifact for {name}")
        found[name] = binary
    require(found.keys() == expected.keys(), f"missing Cargo targets: {expected.keys() - found.keys()}")
    return found


def compile_batch(out, rl, profile, tests):
    release = profile == "release"
    # Cargo test would emit a harness for the example. The debug-only guards
    # on the other hand require Cargo's test profile and never use the probe.
    command = ["cargo", "build"] if release else ["cargo", "test", "--no-run"]
    command += ["--locked", "--offline", "-p", "civvis-ttm",
                "--features", "v2-lab", "--message-format=json-render-diagnostics"]
    if release:
        command += ["--release", "--bin", "v2lab", "--example", PROBE]
    for name in tests:
        command += ["--test", name]
    log = out / "build-tests.log"
    records = out / "cargo.jsonl"
    with records.open("xb") as stdout, log.open("xb") as stderr:
        result = subprocess.run(command, cwd=rl, stdout=stdout, stderr=stderr)
    if result.returncode:
        raise ValueError(f"Cargo failed, see {log}\n{log.read_text()[-1500:]}")
    selected = artifacts(records, rl, Path(os.environ["CARGO_TARGET_DIR"]) / profile, tests, release)
    # The reviewed guards read these test paths from the human-readable build log.
    with log.open("a") as summary:
        for name in tests:
            print(f"  Executable tests/{name}.rs ({selected[name]})", file=summary)
    if release:
        shutil.copyfile(log, out / "build-lab.log")
        (out / "bin").mkdir()
        for name in ("v2lab", PROBE):
            shutil.copy2(selected[name], out / "bin" / name)
    return selected


def checksums(out, selected):
    paths = [out / "revision", out / "cargo.jsonl", out / "build-tests.log", *selected.values()]
    if PROBE in selected:
        paths += [out / "integration", out / "build-lab.log", out / "bin/v2lab", out / "bin" / PROBE]
    return {str(path): digest(path) for path in paths}


def verified(out, src, meta):
    revision = meta["revision"]
    require((out / "revision").read_text().strip() == revision, "changed build revision")
    check_revision(src, revision, meta["pin"])
    rl, profile = src / "civvis-rl", meta["profile"]
    selected = artifacts(out / "cargo.jsonl", rl, rl / "target" / profile,
                         meta["tests"], profile == "release")
    require(checksums(out, selected) == meta["files"], "build changed, refusing stale output")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("build", "verify", "run"):
        cmd = commands.add_parser(name)
        cmd.add_argument("revision", help="full reviewed commit ID")
        cmd.add_argument("output", type=Path, nargs="?" if name == "build" else None)
        if name == "build":
            cmd.add_argument("--slot", default="integration",
                             help="stable cache name shared across worktrees (default: integration)")
            cmd.add_argument("--with-interventions", action="store_true",
                             help="include all five guarded diagnostic targets in the release build")
            cmd.add_argument("--debug", action="store_true", help="build fast test targets only")
            cmd.add_argument("--test", action="append", choices=TESTS, help="narrow a debug build")
        elif name == "run":
            cmd.add_argument("command", nargs=argparse.REMAINDER, help="existing guard and arguments")
    args = parser.parse_args()
    rev = args.revision
    require(re.fullmatch("[0-9a-f]{40}", rev), "supply a full reviewed commit ID")
    repo = Path(git(".", "rev-parse", "--show-toplevel"))
    common = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    require(git(repo, "rev-parse", "--verify", rev + "^{commit}") == rev, "expected a commit")
    pin = git(repo, "rev-parse", f"{rev}:{SIM}")
    require(pin == git(repo, "show", f"{rev}:{PIN}"), "revision has the wrong CIVVIS gitlink")
    out = args.output.resolve() if args.output else None
    building = args.action == "build"
    if building:
        require(not args.test or args.debug, "release checks cannot be narrowed")
        require(not (args.debug and args.with_interventions), "intervention bundle requires release")
        tests = args.test or list(INTERVENTIONS if args.with_interventions else TESTS)
        require(len(set(tests)) == len(tests), "duplicate test target")
        slot = args.slot
        profile = "debug" if args.debug else "release"
    else:
        meta = json.loads((out / "build.json").read_text())
        require(meta["revision"] == rev and meta["pin"] == pin, "different candidate revision or pin")
        slot, profile, tests = meta["slot"], meta["profile"], meta["tests"]
        if profile == "debug":
            require(tests and len(tests) == len(set(tests)) and set(tests) <= set(TESTS),
                    "invalid debug target selection")
        else:
            require(tests in (list(TESTS), list(INTERVENTIONS)), "invalid release target selection")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", slot) and profile in ("release", "debug"),
            "invalid build slot or profile")
    cache = common / "av2-build" / pin / profile / slot
    cache.mkdir(parents=True, exist_ok=True)
    require(cache.resolve() == cache, "redirected cache")
    src = cache / "source"
    rl = src / "civvis-rl"
    os.environ.update(CARGO_TARGET_DIR=str(rl / "target"), CARGO_NET_OFFLINE="true",
                      GIT_ALLOW_PROTOCOL="file", PYTHONDONTWRITEBYTECODE="1")
    for key in ("PYTHONOPTIMIZE", "PYTEST_ADDOPTS", "PYTEST_PLUGINS", "RUST_TEST_THREADS", "RUST_TEST_NOCAPTURE"):
        os.environ.pop(key, None)
    with (cache / "lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError(f"build slot busy: {slot}. Use a different --slot for independent work.")
        if building:
            # With no destination the caller wants the frozen bundle for this
            # revision. An explicit fresh directory always requests a new build.
            automatic = out is None
            latest = cache / "latest"
            spec = dict(revision=rev, pin=pin, slot=slot, profile=profile, tests=tests)
            if automatic and latest.exists():
                candidate = (cache / latest.read_text().strip()).resolve()
                require(candidate.parent == cache, "redirected build directory")
                previous = json.loads((candidate / "build.json").read_text())
                if all(previous[k] == v for k, v in spec.items()):
                    verified(candidate, src, previous)
                    print("Reusing verified frozen build", file=sys.stderr)
                    print(candidate)
                    return
            if automatic:
                out = Path(tempfile.mkdtemp(prefix=rev[:12] + "-", dir=cache))
            else:
                out.mkdir()
            latest.unlink(missing_ok=True)
            (out / "revision").write_text(rev + "\n")
            if profile == "release":
                # The existing Task 28 guard reads integration instead of revision.
                shutil.copyfile(out / "revision", out / "integration")
            prepare(repo, common.parent, src, rev, pin)
            selected = compile_batch(out, rl, profile, tests)
            check_revision(src, rev, pin)
            meta = dict(**spec, files=checksums(out, selected))
            (out / "build.json").write_text(json.dumps(meta, indent=2) + "\n")
            if automatic:
                pending = cache / "latest.tmp"
                pending.write_text(out.name)
                pending.replace(latest)
            print(out)
        else:
            verified(out, src, meta)
            if args.action == "run":
                require(args.command, "supply a guard command")
                env = dict(os.environ, REPO=str(src), PYTHONPATH=str(rl), AV2_BUILD=str(out))
                subprocess.run(args.command, cwd=rl, env=env, check=True, pass_fds=(lock.fileno(),))
                verified(out, src, meta)
            else:
                print(f"Verified {profile} build {rev} at {out}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"av2-build: {error}")
