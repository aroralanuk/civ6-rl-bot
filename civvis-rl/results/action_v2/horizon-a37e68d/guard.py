"""Stage two pinned engineering guards. Require identical allocation under current custody."""
import os
from pathlib import Path
import sys

from scripts.av2 import baseline as b, causes as c
from scripts.av2.causes import require, same

PREVIOUS = ("b27ea41f81635dc7efaed82a86c68cacec6029724af9918773729c7bd318aa75",
            "4eca0728b5ed40517f175055cd0e419da534f5401e75753051c4079dbce15957")
CURRENT = ("b275ef37cce1e32d8e181f08d6924278b83ca64c3b2aff7c4ef5b1c3ca6728d2",
           "f6a1e7401d660ba9345d3c58377cf82876d2d76e5faedb2d5e9f4b1099e11808")
KIT = "10bbd5e3783b4575ee53c8dc8cc0f2f9e1ecc6d861c1beefc3f35e503c6e3797"
RELEASE = "a36ae33f3696ff8246857230fa50a422f03a22aba79b778dcf35d3397a441842"
DISPATCH = "10c084db681140651e320f9a7d0943ded5758bdc66d9e39649e920478ecdfef6"
DIRECT = "30d7350a1837dc437eced2812f602b56a86908ad989caf0627f5cab3bb7f9fa9"


DISPATCH_FILES = ("attempt-01/ledger.jsonl", "attempt-01/coordinator-audit.json",
                  "attempt-01/stdout.jsonl", "attempt-01/resume.jsonl", "attempt-01/resume.stderr",
                  "attempt-01/executor/bounds.json", "attempt-01/executor/fixtures.jsonl",
                  "interventions.json", "verify.log", "dispatch.log",
                  *(f"horizon/{seed}-{seat}.jsonl" for seed in (100123, 100139) for seat in (0, 1)))


def _receipt(root):
    for name in DISPATCH_FILES:
        file = root / name
        require(file.is_file() and not file.is_symlink() and
                (file.stat().st_size == 0) == name.endswith(".stderr"), "incomplete dispatch")
    actual = {name: c.sha(root / name) for name in DISPATCH_FILES}
    require(actual["attempt-01/stdout.jsonl"] == actual["attempt-01/resume.jsonl"]
            == actual["attempt-01/executor/fixtures.jsonl"], "changed dispatcher stdout")
    return actual


def seal(root):
    b.write_json(root / "completed.json", _receipt(root))


def confirm(root):
    file = root / "completed.json"
    require(file.is_file() and not file.is_symlink() and same(c.read(file), _receipt(root)),
            "missing or altered dispatch completion")


def equivalent(old, new):
    require(old["exclusions_sha256"] == PREVIOUS[1]
            and same(new, dict(old, exclusions_sha256=CURRENT[1]))
            and same(new["confirmation"], {"state": "HOLD", "digest": None}),
            "changed allocation, exclusions or confirmation")


def split(path, pinned):
    for name, digest in zip(("split.json", "exclusions.json"), pinned, strict=True):
        file = path / name
        require(not file.is_symlink() and c.sha(file) == digest, "unrecognized " + name)
    return c.read(path / "split.json")


def approve(path, prior):
    equivalent(split(prior, PREVIOUS), split(path, CURRENT))
    ledger = b.campaign(path)
    for seed in (100123, 100139):
        ledger.roster.authorize("engineering", seed)


def replace(text, before, after):
    require(text.count(before) == 1, "unknown guard source")
    return text.replace(before, after)


def sources(assets):
    release = assets / KIT / "release/release28.py"
    direct = assets / RELEASE / "engineering/release.py"
    require(c.sha(release) == DISPATCH and c.sha(direct) == DIRECT, "wrong guard sources")
    old = (f"    assert sha(campaign/'split.json')==sha(root/'split.json')=='{PREVIOUS[0]}'\n"
           "    assert sha(campaign/'exclusions.json')==sha(root/'exclusions.json')")
    return {"release28.py": replace(release.read_text(), old,
                                     "    from guard import approve\n    approve(campaign, root)"),
            "direct.py": replace(direct.read_text(), 'assert c.sha(attempt/"split.json")==g.SPLIT',
                                 'from guard import approve, PREVIOUS\nassert g.SPLIT == PREVIOUS[0]\n'
                                 'approve(attempt, Path(os.environ["E28"]))')}


def stage(folder, create):
    guards = sources(Path(os.environ["AV2_ARTIFACTS"]))
    if create:
        folder.mkdir()
    for name, code in guards.items():
        path = folder / name
        if create:
            with path.open("x") as out:
                out.write(code)
        require(not path.is_symlink() and path.read_bytes() == code.encode(), "changed guard")
        print(name, c.sha(path))


if __name__ == "__main__":
    require(len(sys.argv) == 3 and sys.argv[1] in ("create", "check"), "expected create/check and directory")
    stage(Path(sys.argv[2]), sys.argv[1] == "create")
