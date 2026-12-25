"""Protect the published Task 16 results without simulating more games."""

from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def test_gate_examples():
    subprocess.run([sys.executable, "scripts/ttm_stats.py", "--selftest"], cwd=ROOT, check=True)


def test_published_report_matches_records():
    report = subprocess.check_output(
        [sys.executable, "scripts/ttm_report.py", "results"], cwd=ROOT, text=True
    )
    assert report == (ROOT / "results/ttm_coverage.md").read_text()
    assert ("| C fog | 100 | 18 → 1 | 14 → 1 | -17.000 [-24.000, -10.000] "
            "| 0.00010 | FAIL |") in report
    assert "**D full** — WARNING: zero menu wins would still yield PASS" in report
