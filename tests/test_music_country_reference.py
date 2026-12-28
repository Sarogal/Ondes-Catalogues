"""Offline exact QID country/territory reference tests."""
import unittest

from scripts import music_country_reference as ref


class CountryReferenceTests(unittest.TestCase):
    def test_complete_reference_has_unique_codes_and_nonempty_french_labels(self):
        self.assertEqual(len(ref.COUNTRIES), 249)
        self.assertEqual(len({code for code, _ in ref.COUNTRIES.values()}), 249)
        for qid, (code, label) in ref.COUNTRIES.items():
            self.assertRegex(qid, r"^Q[1-9][0-9]*$")
            self.assertRegex(code, r"^[A-Z]{3}$")
            self.assertTrue(label and label == label.strip())
            self.assertEqual(ref.resolve(qid)["countryIsoAlpha3"], code)
            self.assertEqual(ref.resolve(qid)["countryLabelFr"], label)

    def test_exact_known_pairs_and_provenance(self):
        for qid, code, label in (("Q142", "FRA", "France"),
                                  ("Q183", "DEU", "Allemagne"),
                                  ("Q34", "SWE", "Suède"),
                                  ("Q865", "TWN", "Taïwan")):
            result = ref.resolve(qid)
            self.assertEqual((result["countryIsoAlpha3"], result["countryLabelFr"]), (code, label))
            self.assertIn("oldid=1242608898", result["countryCodeSource"])
            self.assertEqual(result["countryLabelSource"],
                             ref.TAIWAN_LABEL_SOURCE if qid == "Q865" else ref.LABEL_SOURCE)

    def test_territories_not_assigned_to_parent_and_unknown_not_guessed(self):
        self.assertEqual(ref.resolve("Q3769")["countryIsoAlpha3"], "GUF")
        self.assertNotEqual(ref.resolve("Q3769")["countryIsoAlpha3"], ref.resolve("Q142")["countryIsoAlpha3"])
        for unknown in ("Q21", "Q15180", "Q99999999", "Q142 ", "France", None, [], 142):
            self.assertIsNone(ref.resolve(unknown))

    def test_resolved_result_is_not_shared_mutable_state(self):
        row = ref.resolve("Q142")
        row["countryLabelFr"] = "Bad"
        self.assertEqual(ref.resolve("Q142")["countryLabelFr"], "France")


if __name__ == "__main__":
    unittest.main()
