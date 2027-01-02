"""Check the compact records, optionally joining the immutable pre-dispatch archive. No games."""
import argparse
from collections import Counter
from hashlib import sha256
from itertools import product
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
ARCHIVE = "a36ae33f3696ff8246857230fa50a422f03a22aba79b778dcf35d3397a441842"
RUN = "078e38dd0d4b7e6f75cf9895aefc80d150e035016bff340d072428ddcb152092"
PIN = "0e087d42e7e21ccba2bf941a528bf305fc9da50f"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    h = sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def compact():
    accounting = read(HERE / "accounting.json")
    attempts = {r["label"]: r for r in accounting["attempts"]}
    check(len(attempts) == len(accounting["attempts"]) == 16, "attempts")
    uses = Counter()
    for label, attempt in attempts.items():
        uses[attempt["disposition"]] += attempt["starts"]
        check((label == "closing-01") == (attempt["disposition"] == "quarantined"), label)
    check(uses == {"reconciled": 224, "quarantined": 3} and accounting["starts"] == 227
          and all(accounting[k] == v for k, v in uses.items()), "physical uses")

    probe = read(HERE / "horizon.json")
    keys = {(r["seed"], r["seat"], r["fog"]) for r in probe["cases"]}
    check(keys == set(product((100123, 100139), (0, 1), (False, True)))
          and len(probe["cases"]) == 8 and probe["starts"] == 24, "engineering cases")
    totals, missed = Counter(), Counter()
    for r in probe["cases"]:
        totals.update(r["observations"])
        missed.update(r["misses"])
    check(dict(totals) == probe["totals"] and dict(missed) == probe["melee_misses"]
          and (totals["requested"], totals["covered"], totals["decisions"]) == (105002, 31228, 31275)
          and (totals["events"], totals["strike"], totals["melee"]) == (12370, 162, 120)
          and totals["missed_melee"] == sum(missed.values()) == 54
          and missed == {"unit_missing": 51, "no_moves": 1, "other": 2}, "strike totals")
    check(probe["ledger"] == attempts["horizon-01/campaign"]["ledger"]
          and probe["qualification"] == "HOLD", "engineering status")

    release = read(HERE / "reserve.json")
    check(release["simulator"] == PIN and release["promotion"] == "HOLD"
          and release["revision"] == attempts["integrated"]["source"]
          and release["release"]["ledger"] == attempts["release-01-28/attempt-01"]["ledger"],
          "release provenance")
    check(release["counts"] == dict(choices=337, commits=14, events=890, recoveries=32, replans=38, turns=108)
          and release["native"] == dict(joined=36, paths=4, states_per_path=8)
          and release["direct"]["starts"] == 4 and release["release"]["tests"] == 22
          and release["release"]["dispatcher"] == 72 and release["release"]["resume"] == 0,
          "executor checks")
    comparison = release["comparison"]
    check(comparison["unchanged"] == 34 and len(comparison["changes"]) == 2
          and all(r["reports_changed"] and not r["summary_changed"]
                  and r["first_split"] == {"decisions": 9, "relation": "matched_choices"}
                  for r in comparison["changes"]), "changed decisions or scores")
    check(release["forecast"] == dict(historical="PASS", current="FAIL", expected_changes=8,
                                     matched=8, unexpected=2, unchanged=26), "forecast changed")
    probe = release["mechanism"]
    fresh = attempts["closing-02"]
    check(fresh["starts"] == probe["starts"] == 4 and fresh["exit"] == 0
          and fresh["ledger"] == probe["ledger"] and fresh["stdout"] == probe["sha256"],
          "incorrect diagnostic source")
    for seat, (change, steps) in enumerate(zip(release["differences"], probe["differences"], strict=True)):
        check(change["case"] == ["M-V-0-checkpoint", 100139, seat]
              and change["differences"][0][1:] == [["exact", "unit_changed"][seat], "city_changed"],
              "disposition")
        check([r["action"] for r in steps] == ["found_city", "move", "end_turn"], "probe boundaries")
        for r in steps:
            v = r["vectors"]
            projected, observed = v["total"]
            check((r["seat"], r["turn"]) == (seat, 2 - seat) and not r["other_changes"]
                  and v["model"][0] == v["model"][1] == projected
                  and projected["production"] == 5 and observed == dict(projected, production=6)
                  and v["adjustment"][0] is None and v["adjustment"][1]["production"] == 1,
                  "public yield discrepancy")
    check(len(probe["differences"]) == 2, "seat count")
    print("Verified engineering accounting, eight T250 cases and both yield diagnostics. HOLD.")


def archive(root):
    index = root / "SHA256SUMS"
    check(digest(index) == ARCHIVE, "wrong archive")
    lines = index.read_text().splitlines()
    check(len(lines) == 952, "inventory size")
    for line in lines:
        expected, name = line.split("  ", 1)
        check(digest(root / name) == expected, name)
    w = root / "engineering"
    for name, source in (("horizon.json", "horizon-01/summary.json"), ("reserve.json", "reserve.json"),
                         ("accounting.json", "accounting.json")):
        check((HERE / name).read_bytes() == (w / source).read_bytes(), name)
    check((w / "horizon-01/rechecked.log").read_bytes() ==
          (w / "horizon-01/rechecked-strict.log").read_bytes(), "reader delta")
    live = w / "integrated/attempt"
    preview = w / "integrated/attempt.preview"
    check(not (live / "causes").exists() and len((live / "ledger.jsonl").read_text().splitlines()) == 3,
          "expected pre-dispatch snapshot")
    check(digest(preview / "run.json") == RUN == (preview / "checked").read_text().strip()
          == (preview / "run").read_text().strip(), "unmatched run")
    run = read(preview / "run.json")
    binding = read(live / "causes-inputs.json")
    check(len(binding) == 17 and run["inputs_sha256"] == (binding | {
        "causes-inputs.json": digest(live / "causes-inputs.json")}), "input binding")
    for name, value in binding.items():
        check(digest(live / name) == value, name)
    starts = [json.loads(line) for line in (preview / "schedule.jsonl").read_bytes().splitlines()]
    expected = [dict(seed=s, role="dev", stage=arm, seat=seat, fog=fog)
                for s, fog, seat, arm in product(range(10000, 10050), (False, True), (0, 1),
                                                 ("N", "M", "M-toggle"))]
    check(starts == expected and run["workers"] == 1 and run["seeds"] == list(range(10000, 10050)),
          "changed schedule")
    print("Verified 952 files and the 600-start projection. No development results in this snapshot.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    compact()
    if args.archive:
        archive(args.archive)
