"""Synthetic-only tests for the conservative editorial gate."""
import unittest
from automation.concerts import licensed_hellfest_2010s_nominations as gate


class Licensed2010sTests(unittest.TestCase):
    def test_language_and_compound_holds(self):
        for label in ("Example (en)", "Example (de)", "Example (no)"):
            self.assertEqual(gate.hold_reason(label), "language_suffix")
        self.assertEqual(gate.hold_reason("Example / Other"), "compound")

    def test_explicit_holds_do_not_rewrite(self):
        for label in ("???", "[[D Living Dead!]]", "Redemption Lauréat Voice of Hell",
                      "Body Count ft Ice-T", "Nigthmare"):
            self.assertEqual(gate.hold_reason(label), "editorial_hold")

    def test_real_name_punctuation_is_not_blanket_rejected(self):
        for label in ("Justin(e)", "Sunn O)))", "Y&T", "D.R.I.", "16", "1349",
                      "Demons & Wizards", "KoЯn"):
            self.assertIsNone(gate.hold_reason(label))

    def test_expected_inventory(self):
        self.assertEqual(sum(gate.EXPECTED), 1433)
        self.assertEqual(sum(gate.EXPECTED_RETAINED), 1364)
        self.assertEqual(len(gate.ARTIFACT_SHA256), 64)

    def test_unreviewed_artifact_rejected(self):
        for value in (None, {}, {"schema": gate.SCHEMA, "source": gate.SOURCE,
                                 "publicationAllowed": False, "approvalsProposed": 0}):
            with self.assertRaises(ValueError):
                gate.review_artifact(value)
