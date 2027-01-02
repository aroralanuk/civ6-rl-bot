"""Zero-start checks for the two historical split commitments."""
from copy import deepcopy
from unittest import TestCase

import guard


def document():
    return dict(base="old", pin="p", schema="av2.split/1", policy_sha256="policy",
                roles=dict(engineering=[100123, 100139], dev=[1, 2]),
                confirmation=dict(state="HOLD", digest=None), exclusions_sha256=guard.PREVIOUS[1])


class Match(TestCase):
    def setUp(self):
        self.old = document()
        self.new = dict(deepcopy(self.old), exclusions_sha256=guard.CURRENT[1])

    def test_only_exclusion_commitment_differs(self):
        guard.equivalent(self.old, self.new)
        self.assertEqual(self.old, document())

    def test_rejects_changed_allocation(self):
        for field, value in (("base", "new"), ("pin", "q"), ("schema", "old"), ("extra", False),
                             ("policy_sha256", "other"), ("exclusions_sha256", "bad"),
                             ("roles", dict(self.old["roles"], dev=[2, 1])),
                             ("confirmation", dict(state="SEALED", digest=None))):
            with self.subTest(field=field), self.assertRaises(ValueError):
                guard.equivalent(self.old, dict(self.new, **{field: value}))

    def test_requires_old_reference(self):
        with self.assertRaises(ValueError):
            guard.equivalent(self.new, self.new)

    def test_rejects_unchanged_confirmation_if_unheld(self):
        self.new["confirmation"]["state"] = self.old["confirmation"]["state"] = "SEALED"
        with self.assertRaises(ValueError):
            guard.equivalent(self.old, self.new)

    def test_no_partial_patches(self):
        for text in ("", "    gate\n    gate\n"):
            with self.assertRaises(ValueError):
                guard.replace(text, "    gate", "    replacement")


class Completion(TestCase):
    def test_direct_controls_require_a_closed_dispatch(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "attempt-01"
            folder.mkdir()
            (folder / "coordinator-audit.json").write_text("{}")
            with self.assertRaises(ValueError):
                guard.confirm(root)
            for name in guard.DISPATCH_FILES:
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"" if name.endswith(".stderr") else b"result")
            guard.seal(root)
            guard.confirm(root)
            with self.assertRaises(FileExistsError):
                guard.seal(root)
            (folder / "resume.stderr").write_text("unexpected start")
            with self.assertRaises(ValueError):
                guard.confirm(root)
