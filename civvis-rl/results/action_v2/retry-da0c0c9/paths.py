"""Locate the first disagreement in each validated path, retaining unmatched suffixes."""
from itertools import zip_longest
import json


def compare(live, archive):
    """Keep raw stamps intact. Only stamps from clones at the earlier horizon enter the match."""
    out = []
    matched = True
    for i, (step, old) in enumerate(zip_longest(live, archive)):
        row = dict(step=i, turn=(step or old)["turn"], action=(step or old)["action"], index=(step or old)["index"])
        if step is None or old is None:
            differences = ["missing_live" if step is None else "missing_archive"]
        else:
            current = dict(step)
            current["before"], current["after"] = current.pop("at_three")
            differences = [key for key in ("index", "source", "turn", "prefix_len", "menu", "action")
                           if current[key] != old[key]]
            for side in ("before", "after"):
                for field in ("game", "visible", "log"):
                    if current[side][field] != old[side][field]:
                        differences.append(side + "." + field)
            row.update(archived_before=old["before"], archived_after=old["after"],
                       adjusted_before=current["before"], adjusted_after=current["after"])
        matched = matched and not differences
        out.append(dict(row, differences=sorted(differences), through_step=matched))
    return out


def report(founding, text, outcomes):
    rows = []
    for line, (key, old, site), row in zip(text.splitlines(), founding._paths(), outcomes, strict=True):
        case = json.loads(line.removeprefix(founding.TAG))
        records = compare(case["evidence"]["path"], old)
        if key != (row["seed"], row["seat"]) or records[-1]["through_step"] != row["matched"]:
            raise ValueError("inconsistent founding history")
        for event in records:
            rows.append(dict(seed=key[0], seat=key[1], archived_city=site[0], archived_center=site[1], **event))
    return rows
