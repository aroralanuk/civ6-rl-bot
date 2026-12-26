"""Join Task 25 terminal witnesses and prepare corrected copies of its frozen tools.

Run from civvis-rl with 'python -m scripts.av2.controls ARCHIVE NEW_DIRECTORY'.
This only stages the reproduction scripts. It never imports them or starts a game.
"""

import argparse
import json
import re
from hashlib import sha256
from pathlib import Path

# results/action_v2/controls-34e139886c4f/manifest.json, local_inventory_sha256
INVENTORY = "ac87a24f1fd7ee2dd4a8f7898a6e5e76c4761a821fd5a3e7e733914d1c90f9e6"
FILES = ("guard25.py", "audit25.py", "audit_diagnosed.py", "compare_controls.py",
         "resume.py", "integration", "fog/build.py", "fog/visibility.rs",
         "fog/probe.py", "fog/check_evidence.py")


def exact(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)


def check_terminals(row, events):
    """Additional joins for the strict and diagnosed audits, before either can pass.

    N0=N and N_vs_U compare executions. A replay's BEFORE digest is the source
    execution. Its AFTER digest describes the reconstructed game, which may
    differ from the source and remains subject to the independent replay checks.
    """
    key = row["key"]

    def require(test, reason):
        if not test:
            raise ValueError(f"{key}: {reason}")

    n, u = row["native_detail"], row["ttm_detail"]
    counters = n["counters"]
    orders = counters["successful_orders"]
    require(counters["n0_equal"] == 1 and counters["N0_vs_N_drift_boundaries"] == 0,
            "independent native drift")
    require((n["id"], u["id"]) == ("N", "U") and u["counters"]["successful_orders"] == orders
            and n["end_cause"] == u["end_cause"] and exact(row["native"]) == exact(row["ttm"]),
            "inconsistent control outcomes")
    required = {("N", "N0=N"), ("U", "N_vs_U"), ("N", "full_log_replay"), ("U", "full_log_replay")}
    found = {}
    for event in events:
        status = event["status"]
        pair = event["arm"], status
        resources = {c["field"]: (c["before"], c["after"]) for c in event["resources"]}
        if event["end_cause"] is None:
            # The first N_vs_U divergence can share its label with the terminal comparison.
            require(status not in ("N0=N", "full_log_replay") and "summary" not in resources,
                    "terminal evidence missing end cause")
            continue
        require(pair in required and pair not in found, f"unexpected or repeated {pair}")
        replay = status == "full_log_replay"
        require(event["error"] is None and exact(event["key"]) == exact(key)
                and event["turn"] == row["native"]["turn"] and event["seat"] == key["seat"]
                and event["end_cause"] == n["end_cause"]
                and event["origin"] == ("reconstructed" if replay else "observed"),
                f"incorrect terminal metadata for {pair}")
        require(len(resources) == len(event["resources"]) and resources.get("log_len") == (orders, orders),
                f"incorrect terminal resources for {pair}")
        if not replay:
            require(exact(resources.get("summary")) == exact([row["native"], row["ttm"]]),
                    f"incorrect terminal summary for {pair}")
        for endpoint in (event["before"], event["after"]):
            require(endpoint.keys() == {"game", "log", "visible"}
                    and all(re.fullmatch(r"fnv1a64:[a-f0-9]{16}", endpoint[k]) for k in ("game", "log"))
                    and re.fullmatch(r"[a-f0-9]{64}", endpoint["visible"]), f"invalid digest for {pair}")
        found[pair] = event
    require(found.keys() == required, f"missing terminal evidence {required - found.keys()}")
    native = found["N", "full_log_replay"]
    unrestricted = found["U", "full_log_replay"]
    n0 = found["N", "N0=N"]
    nu = found["U", "N_vs_U"]
    require(n0["before"] == n0["after"] == native["before"] == nu["before"],
            "disconnected native terminal")
    require(nu["after"] == unrestricted["before"], "disconnected unrestricted terminal")
    require(all(nu["before"][k] == nu["after"][k] for k in ("game", "log")), "N/U state or log drift")
    require(native["after"] == unrestricted["after"], "disconnected reconstructions")


def protect(name, data):
    """Apply the review fixes to a copy of a script from the pinned inventory."""
    guard = b'if not __debug__:\n    raise RuntimeError("disable Python optimization for Task 25")\n'
    signatures = {"audit25.py": b"def check_pair(r,events):\n",
                  "audit_diagnosed.py": b"def check_pair(r,events,proof=None):\n"}
    if name in signatures:
        signature = signatures[name]
        if data.count(signature) != 1:
            raise ValueError("unexpected control audit entry point")
        check = (b"    from control_evidence import check_terminals\n"
                 b"    check_terminals(r, events)\n")
        data = data.replace(signature, signature + check)
    return guard + data.replace(b"assert __debug__\n", b"")


def prepare(archive, dest):
    """Pin the historical sources and leave the original evidence untouched."""
    inventory = (archive / "SHA256SUMS").read_bytes()
    if sha256(inventory).hexdigest() != INVENTORY:
        raise ValueError("unexpected Task 25 inventory")
    hashes = {name: digest for digest, name in (s.split("  ", 1) for s in inventory.decode().splitlines())}
    files = {}
    for name in FILES:
        source = "coordinator/" + name
        data = (archive / source).read_bytes()
        if sha256(data).hexdigest() != hashes[source]:
            raise ValueError(f"changed source {source}")
        files[name] = protect(name, data) if name.endswith(".py") else data
    dest.mkdir()
    (dest / "fog").mkdir()
    (dest / "control_evidence.py").write_bytes(Path(__file__).read_bytes())
    for name, data in files.items():
        (dest / name).write_bytes(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    prepare(args.archive, args.destination)
