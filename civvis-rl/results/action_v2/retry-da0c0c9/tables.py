"""Derive the trial, proposal and founding tables from validated reports."""
import csv
import io
import json


def _table(fields, rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=fields.split(), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: json.dumps(v, sort_keys=True, separators=(",", ":"), allow_nan=False)
                         if isinstance(v, (dict, list)) else v for k, v in row.items()})
    return stream.getvalue()


def tables(comparison, founding):
    keys = "branch turn mask arm"
    trials, requests = [], []
    for outcome, pair in zip(comparison["rows"], comparison["pairs"], strict=True):
        identity = {key: outcome[key] for key in keys.split()}
        if any(pair[k] != v for k, v in identity.items()):
            raise ValueError("correspondence between trial and proposal changed")
        trials.append(dict(outcome, **{k: v for k, v in pair.items() if k != "ledger"}))
        for entry in pair["ledger"]:
            requests.append(dict(identity, **{k: entry[k] for k in ("plan", "offset", "status", "action")}))
    sites, candidates = [], []
    for panel in founding["rows"]:
        row = panel.copy()
        resources = row.pop("resources")
        row["candidates"] = len(resources)
        sites.append(row)
        for resource in resources:
            candidates.append(dict(seed=row["seed"], seat=row["seat"], matched=row["matched"], **resource))
    return {
        "retry.csv": _table(keys + " action index status submitted scout_queued debit plot birth farm moved "
                            "destination work recovered control_attempts attempts control_cancelled cancelled "
                            "prevented rollbacks commits automatic synthetic origin replan", trials),
        "requests.csv": _table(keys + " plan offset status action", requests),
        "tails.csv": _table(keys + " action status literal paid_actor same_destination forgotten_moves",
                            comparison.get("tails", [])),
        "founding.csv": _table("seed seat turn city center indices matched closing projected model native observed "
                               "correction cleared remaining candidates isolated forecast native_ledger public_ledger "
                               "cleared_ledger", sites),
        "paths.csv": _table("seed seat archived_city archived_center step turn action index through_step differences "
                            "archived_before adjusted_before archived_after adjusted_after", founding.get("paths", [])),
        "resources.csv": _table("seed seat matched pos name production bare alone without alone_correction "
                                "without_correction", candidates),
    }
