"""Publish the first choice of every additional plan, including failed plans and missing controls."""
import csv
import io
import json


def record(r):
    selected = r["selection"]
    out = {k: r[k] for k in ("variant", "seed", "seat", "turn", "plan", "recovered")}
    out.update(decision=selected["decision"], index=selected["index"], action=selected["action"])
    paired = True
    for name in ("legacy", "zero"):
        ref = r[name]
        missing = name == "zero" and not r["zero_matched_memory"]
        compared = not missing and "proposal" in ref
        label = "missing_fresh_zero" if missing else ref.get("reason", ref["relation"])
        out[name] = label
        out[name + "_split"] = None if missing else ref.get("first")
        for field in ("action", "index", "source", "same_after"):
            out[name + "_" + field] = ref[field] if compared else None
        out[name + "_same_menu"] = same_menu = selected["menu"] == ref["menu"] if compared else None
        out[name + "_same_proposal"] = ([a["action"] for a in r["proposal"]] ==
                                        [a["action"] for a in ref["proposal"]]) if compared else None
        paired &= same_menu is True and label in ("same_choice", "different_choice")
    return dict(out, paired=paired)


def table(records):
    rows = list(map(record, records))
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=rows[0], lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: json.dumps(v, separators=(",", ":"), sort_keys=True) if isinstance(v, dict)
                         else v for k, v in row.items()})
    return text.getvalue(), sum(r["recovered"] and r["paired"] for r in rows)


def physical(cases):
    """Audit indexed R/V choices on these records. A previously refused action is masked all turn."""
    summary = dict(indexed=0, refused=0, expanded_moves=0, direct_moves=0)
    for (_, _, seat), case in cases.items():
        arm = case["row"]["executor"]
        if arm not in ("R", "V"):
            continue
        seen, refused = set(), set()
        for e in case["events"]:
            if e["arm"] != arm or e["index"] is None:
                continue
            a = e["action"]
            key = (e["turn"], json.dumps(a, sort_keys=True))
            pair = (*key, e["before"]["visible"])
            if key in refused:
                raise ValueError("physical order retried after a refusal")
            if pair in seen:
                raise ValueError("repeated visible state and physical order")
            seen.add(pair)
            summary["indexed"] += 1
            if e["refused"]:
                refused.add(key)
                summary["refused"] += 1
                continue
            if a["type"] != "move":
                continue
            # This check is specific to the panel's ordinary noncombat Move orders.
            delta, = [x for x in e["units"] if x["field"] == str(a["unit"])]
            before, after = delta["before"], delta["after"]
            if not (before and after and before["id"] == after["id"] == a["unit"]
                    and before["owner"] == after["owner"] == seat
                    and before["pos"] != after["pos"] == a["to"]
                    and 0 <= after["moves_left"] < before["moves_left"]
                    and e["before"]["visible"] != e["after"]["visible"]):
                raise ValueError("unverified physical move")
            summary["expanded_moves" if e["status"] == "expansion_applied" else "direct_moves"] += 1
    return summary
