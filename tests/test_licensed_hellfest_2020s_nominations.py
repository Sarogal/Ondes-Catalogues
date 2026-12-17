"""Offline tests of the exact 2020s editorial contract."""
import unittest
from automation.concerts import licensed_hellfest_2020s_nominations as gate

class Licensed2020sTests(unittest.TestCase):
    def test_language_suffix_and_compound_holds(self):
        for label in ("Example (en)", "Example (de)", "Example (no)"):
            self.assertEqual(gate.hold_reason(label), "language_suffix")
        self.assertEqual(gate.hold_reason("Example / Other"), "compound")

    def test_explicit_holds_do_not_rewrite(self):
        for label in ("Body Count ft. Ice-T", "The Offsprings", "Novelist",
                      "Sun O)))", "Mikkey Dee with Friends", "††† (Crosses)"):
            self.assertEqual(gate.hold_reason(label), "editorial_hold")

    def test_real_name_punctuation_is_not_blanket_rejected(self):
        for label in ("(Dolch)", "Sunn O)))", "Therapy?", "Y&T", "D.R.I.",
                      "16", "1349", "Bruit ≤", "KoЯn"):
            self.assertIsNone(gate.hold_reason(label))

    def test_expected_inventory(self):
        self.assertEqual(sum(gate.EXPECTED), 994)
        self.assertEqual(sum(gate.EXPECTED_RETAINED), 963)
        self.assertEqual(len(gate.ARTIFACT_SHA256), 64)
        self.assertEqual(gate.DATES[:2], (("2022-06-17", "2022-06-19"),
                                          ("2022-06-23", "2022-06-26")))

    def test_unreviewed_artifact_rejected(self):
        for value in (None, {}, {"schema": gate.SCHEMA, "source": gate.SOURCE,
                                 "publicationAllowed": False, "approvalsProposed": 0}):
            with self.assertRaises(ValueError):
                gate.review_artifact(value)
