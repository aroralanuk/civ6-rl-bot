"""Exercise the deployment reader on in-memory copies of the original evidence."""
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from scripts.av2 import deployment as d
from scripts.av2.causes import require, compact, decode


def challenge(text):
    expected = d.verify(text)
    lines = text.splitlines(keepends=True)
    label = "av2_deployment case "
    rejected = Counter()
    retained = Counter()
    for i, line in enumerate(lines):
        if not line.startswith(label):
            continue

        def alter(branch, fn):
            changed = decode(line[len(label):])
            fn(changed["branches"][branch])
            copy = lines[:]
            copy[i] = label + compact(changed).decode() + "\n"
            require(copy[i] != line, "mutation had no effect")
            return d.verify("".join(copy))

        def reject(j, reason, fn):
            try:
                alter(j, fn)
            except ValueError:
                rejected[reason] += 1
            else:
                raise ValueError(f"accepted edited {i}/{j} {reason}")

        for j, entry in enumerate(decode(line[len(label):])["branches"]):
            if entry["trial"] is None:
                reject(j, "invented setup", lambda b: b.update(setup=[[0,d.END]]))
                continue

            def trial(reason, fn):
                reject(j, reason, lambda b: fn(b["trial"]))

            reject(j, "wrong clearance index", lambda b: b["setup"][-1].__setitem__(0, 999))
            trial("omitted last setting", lambda t: t["cells"].pop())
            trial("double retry", lambda t: t["cells"][7].update(retry=d.END))
            trial("submitted end", lambda t: t["cells"][1]["attempts"].append([0, d.END]))
            trial("order without offer", lambda t: t["cells"][0].update(attempts=t["cells"][4]["attempts"]))
            trial("swapped menu index", lambda t: t["restored"].reverse())
            if not entry["trial"]["cells"][5]["retry"]:
                continue

            def debit(t):
                for cell in t["cells"][4:]:
                    cell["paid"]["state"]["gold"] += 1.0
                    cell["after"]["gold"] += 1.0

            def redirect(t):
                for cell in t["cells"][4:]:
                    if len(cell["attempts"]) == 2:
                        unit = cell["attempts"][1][1]["unit"]
                        actor, = [u for u in cell["after"]["units"] if u["id"] == unit]
                        actor["pos"][0] += 1

            def collision(t):
                literal, fresh = t["cells"][4:6]
                literal.update(request=fresh["retry"], attempts=fresh["attempts"], after=fresh["after"])

            trial("wrong price throughout", debit)
            trial("wrong destination throughout", redirect)
            trial("unearned literal arrival", collision)
            trial("retry using projected actor", lambda t: t["cells"][5].update(retry=t["cells"][5]["proposed"]))
            if not expected["forecast_met"]:
                continue

            # These are failed proposals. Retain the successful Buy and charge the plan.
            def failure(b):
                cell = b["trial"]["cells"][5]
                cell.update(retry=None, retry_error="expected one mobile Warrior at the center and the quoted debit",
                            attempts=cell["attempts"][:1], after=cell["paid"]["state"])

            measured = alter(j, failure)
            require(not measured["forecast_met"] and len(measured["failures"]) == 1
                    and measured["totals"] == dict(expected["totals"], arrived=17, decisions=41),
                    "lost negative result or changed retry cost")
            retained["charged failed retry"] += 1
    return dict(rejected=dict(rejected), retained=dict(retained))


if __name__ == "__main__":
    print(json.dumps(challenge(Path(sys.argv[1]).read_text()), sort_keys=True, indent=2))
