"""Run independent AV2 Python fixtures locally. This never certifies a signed suite."""
import argparse
import sys

from . import fast


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modules", nargs="*", help="module names, e.g. causes strike (default: all AV2 fixtures)")
    args = parser.parse_args(argv)
    files = (fast.ROOT / "tests/python").glob("test_av2_*.py")
    available = {p.stem.removeprefix("test_av2_") for p in files}
    # Full-grid checks dominate the wall time. Start them while other slots
    # can still work through the short modules. Respect explicit selections.
    grids = ("screen_panel", "screen_evidence", "interventions")
    modules = args.modules or [name for name in grids if name in available] + sorted(available.difference(grids))
    if not modules or len(modules) != len(set(modules)) or not set(modules) <= available:
        parser.error("expected distinct test modules from tests/python/test_av2_*.py")
    try:
        report = fast.run((None, fast.python_test(name)) for name in modules)
    except ValueError as exc:
        parser.error(str(exc))
    failed = [name for name, row in zip(modules, report, strict=True) if not row["passed"]]
    if failed:
        print("Failed AV2 fixtures:", *failed, file=sys.stderr)
        return 1
    print(f"Passed all {len(report)} AV2 fixture modules")
    return 0


if __name__ == "__main__":
    sys.exit(main())
