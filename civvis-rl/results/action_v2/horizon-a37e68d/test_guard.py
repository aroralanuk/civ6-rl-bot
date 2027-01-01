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
