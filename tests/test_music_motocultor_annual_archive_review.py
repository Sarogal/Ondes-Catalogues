"""Synthetic guards for the attributed annual quarantine artifact."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from automation.concerts.festival_music_encyclopedia import archive_observations
from scripts import music_motocultor_annual_archive_probe as annual
from scripts import music_motocultor_annual_archive_review as review
from scripts import music_motocultor_archive_review as daily
from tests.test_music_motocultor_annual_archive_probe import fixture, response, TODAY


def marked_fixture():
    html = fixture()
    start = html.index("Édition 2013")
    before, after = html[:start], html[start:]
    return before + after.replace("Example Beta", "<s><a>Example Beta</a></s>", 1)


def inventory(body):
    result = annual.diagnostic(body, TODAY)
    return ({r["year"]: tuple(r[k] for k in review.FIELDS) for r in result["editions"]},
            result["distinctPrimaryTokensAcrossEditions"])


class AnnualReviewTests(unittest.TestCase):
    def make_review(self, body):
        expected, distinct = inventory(body)
        with patch.object(review, "EXPECTED", expected), patch.object(review, "EXPECTED_DISTINCT", distinct):
            return review.build_review(body, TODAY)

    def test_exact_inventory_rejects_changed_counts_or_revision(self):
        for body in (response(marked_fixture()), response(marked_fixture(), revid=1)):
            with self.assertRaises(ValueError):
                review.build_review(body, TODAY)

    def test_attribution_and_struck_token_preserve_unaffected_names(self):
        value = self.make_review(response(marked_fixture()))
        self.assertEqual(value["schema"], review.SCHEMA)
        self.assertEqual(value["excludedYears"], [2020, 2021])
        self.assertEqual(tuple(r["year"] for r in value["editions"]), annual.YEARS)
        row = next(r for r in value["editions"] if r["year"] == 2013)
        self.assertEqual(row["lineup"], ["Example Alpha", "Example Beta", "Example Gamma."])
        self.assertEqual(row["struckOutIndices"], [1])
        self.assertTrue(all(not r["struckOutIndices"] for r in value["editions"] if r["year"] != 2013))
        self.assertTrue(all(r["dateSource"].startswith("https://") for r in value["editions"]))
        self.assertTrue(all(r["sourceLicense"] == daily.LICENSE and r["attributionUrl"] == daily.ATTRIBUTION_URL
                            and r["performanceVerified"] is False for r in value["editions"]))
        self.assertFalse(value["editionDatesVerifiedByWorkflow"])
        self.assertTrue(value["quarantineRender"])
        self.assertTrue(value["requiresEditorialReview"])
        self.assertFalse(value["publicationAllowed"])
        self.assertEqual(value["approvalsProposed"], 0)

    def test_review_not_generic_archive(self):
        value = self.make_review(response(marked_fixture()))
        for archive in (value, {"schema": 2, "knownFestivals": value["editions"]}):
            with self.assertRaises(ValueError):
                list(archive_observations(archive, TODAY))

    def test_strike_must_cover_exactly_one_complete_token(self):
        for old, replacement in (("<s><a>Example Beta</a></s>", "<s>Example</s> Beta"),
                                 ("<s><a>Example Beta</a></s>", "<s>Example Beta, Example Delta</s>"),
                                 ("<s><a>Example Beta</a></s>", "<s>Example Beta</s><s>Extra</s>")):
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                self.make_review(response(marked_fixture().replace(old, replacement)))

    def test_no_hidden_or_injected_unsafe_marker(self):
        for html in (marked_fixture().replace("Example Alpha", "<span hidden>Example Alpha</span>", 1),
                     marked_fixture().replace("Example Alpha", "Example &#xE000;Alpha", 1),
                     marked_fixture().replace("Example Alpha", "Example \ue001Alpha", 1)):
            with self.assertRaises(ValueError):
                self.make_review(response(html))

    def test_secondary_notes_never_become_artist_names(self):
        html = marked_fixture().replace("</li></ul>", "</li><li>Cancelled Example annulé, Replacement Name"
                                       "</li></ul><p>Un artiste a annulé.</p>", 1)
        value = self.make_review(response(html))
        first = value["editions"][0]
        self.assertEqual(first["lineup"], ["Example Alpha", "Example Beta", "Example Gamma."])
        self.assertEqual(first["diagnostic"]["secondaryCancellationLists"], 1)
        self.assertEqual(first["diagnostic"]["cancellationParagraphs"], 1)
        self.assertNotIn("Replacement Name", json.dumps(value))
        self.assertNotIn("Cancelled Example", json.dumps(value))
        self.assertEqual(len(first["secondaryNotesSha256"]), 64)

    def test_render_changes_dont_become_trust_and_nominal_change_is_detected(self):
        original = self.make_review(response(marked_fixture()))
        different_html = self.make_review(response(marked_fixture().replace("Example Alpha", "<b>Example Alpha</b>", 1)))
        different_label = self.make_review(response(marked_fixture().replace("Example Alpha", "Different Alpha", 1)))
        self.assertNotEqual(original["sourceSha256"], different_html["sourceSha256"])
        self.assertEqual(original["nominalSha256"], different_html["nominalSha256"])
        self.assertNotEqual(original["nominalSha256"], different_label["nominalSha256"])
        self.assertTrue(all(x["quarantineRender"] for x in (original, different_html, different_label)))
        self.assertFalse(original["renderFingerprintMatched"])

    def test_counts_only_and_exclusive_write(self):
        value = self.make_review(response(marked_fixture()))
        counts = review.counts(value)
        self.assertEqual(counts["rawObservations"], 33)
        self.assertEqual(counts["rawDistinctNames"], 3)
        self.assertEqual(counts["struckOutObservations"], 1)
        self.assertNotIn("Example", json.dumps(counts))
        self.assertFalse(counts["publicationAllowed"])
        with tempfile.TemporaryDirectory() as root:
            a = Path(root) / "review.json"
            daily.write_review(a, value)
            before = a.read_bytes()
            with self.assertRaises(FileExistsError):
                daily.write_review(a, {})
            self.assertEqual(a.read_bytes(), before)
