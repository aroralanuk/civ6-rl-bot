"""Compact views of the five checks and the two complete T51 seat-zero plans."""
import csv
import io
import json


def _csv(rows):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: json.dumps(v, separators=(",", ":")) if isinstance(v, (list, dict))
                         else v for k, v in row.items()})
    return buf.getvalue()


def tables(comparison, text):
    checks = [item for line in text.splitlines()
              for item in json.loads(line.split(" ", 2)[2])["checks"]]
    summary, guards, births, requests = [], [], [], []
    for row, check in zip(comparison["assignments"], checks, strict=True):
        key = {k: row[k] for k in ("seed", "seat", "branch", "turn", "variant", "mask")}
        proof = check["projection"]["step"]
        actor = row["paid"]
        before, after = {}, {}
        if proof:
            def unit(panel):
                return next(u for u in proof[panel]["roster"]["units"] if u["id"] == actor)
            before, after = unit("before"), unit("immediate")
            for label in ("immediate", "pending"):
                panel = proof[label]
                if panel is None:
                    continue
                used = row["applied"] and (label == "immediate" or row["pending_checked"])
                diff = panel["difference"] or {}
                guards.append(dict(key, stage=label, used_in_decision=used, view=panel["view"],
                                   failure=panel["failure"], field=diff.get("field"), id=diff.get("id"),
                                   expected=diff.get("expected"), observed=diff.get("observed"),
                                   visible_before=proof["before"]["visible_origins"],
                                   visible_after=panel["visible_origins"]))
        summary.append(dict(key, paid=actor, free=row["free"], scout_queued=row["scout_queued"],
                            arrived=row["arrived"], origin=before.get("pos"), endpoint=after.get("pos"),
                            moves_before=before.get("moves"), moves_after=after.get("moves"),
                            clone_applied=row["applied"], move_status=row["move_status"],
                            first_failure=row["first_failure"], reason=row.get("reason"),
                            missing=row["missing"], lost_sight=row["lost_sight"],
                            partial=row["partial"], commits=row["commits"], rollbacks=row["rollbacks"]))
        for record in row["births"]:
            actual, = record["observed"]
            projected, = record["projected"]
            births.append(dict(key, plan=record["plan"], offset=record["offset"], unit=actual["kind"],
                               projected=projected["id"], observed=actual["id"], tile=actual["pos"],
                               failure=record["failure"]))
    for arm in ("stop", "recheck"):
        for entry in comparison["birth_comparison"][arm]["ledger"]:
            requests.append(dict(arm=arm, plan=entry["plan"], offset=entry["offset"],
                                 request=entry["action"], status=entry["status"]))
    return {name + ".csv": _csv(data) for name, data in (
        ("steps", summary), ("checks", guards), ("births", births), ("requests", requests))}
