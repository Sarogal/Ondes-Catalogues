"""Synthetic-only tests for the pinned Motocultor review export."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import music_motocultor_archive_probe as probe
from scripts import music_motocultor_archive_review as review
from tests.test_music_motocultor_archive_probe import fixture, response, TODAY


class MotocultorReviewTests(unittest.TestCase):
    def make_review(self, body):
        digest = hashlib.sha256(probe.response_snapshot(body)).hexdigest()
        report = probe.diagnostic(body, TODAY)
        expected = {r["year"]: (r["dailyTokenCounts"], r["distinctTokens"],
                                r["possibleEditorialHolds"]) for r in report["editions"]}
        with patch.object(review, "HTML_SHA256", digest), \
                patch.object(review, "EXPECTED", expected), \
                patch.object(review, "EXPECTED_DISTINCT", report["distinctTokensAcrossEditions"]):
            return review.build_review(body, TODAY)

    def test_exact_pinned_guard_rejects_unreviewed_bytes(self):
        with self.assertRaises(review.ReviewHeld) as held:
            review.build_review(response(), TODAY)
        self.assertEqual(held.exception.reason, "html_fingerprint_changed")
        self.assertNotIn("Example", json.dumps(held.exception.report))
        self.assertFalse(held.exception.report["publicationAllowed"])

    def test_fingerprint_alone_cannot_bypass_inventory(self):
        body = response()
        digest = hashlib.sha256(probe.response_snapshot(body)).hexdigest()
        with patch.object(review, "HTML_SHA256", digest), self.assertRaises(ValueError):
            review.build_review(body, TODAY)

    def test_attribution_provenance_and_no_authority(self):
        result = self.make_review(response())
        self.assertEqual(len(result["editions"]), 3)
        self.assertFalse(result["publicationAllowed"])
        self.assertEqual(result["approvalsProposed"], 0)
        self.assertTrue(result["requiresEditorialReview"])
        for row in result["editions"]:
            self.assertEqual(row["slug"], "motocultor-festival")
            self.assertEqual(row["source"], probe.SOURCE)
            self.assertEqual(row["sourceLicense"], "CC-BY-SA-4.0")
            self.assertEqual(row["licenseUrl"], review.LICENSE_URL)
            self.assertIn("action=history", row["attributionUrl"])
            self.assertFalse(row["performanceVerified"])
            self.assertFalse(row["publicationAllowed"])

    def test_source_punctuation_and_ambiguous_names_preserved(self):
        html = fixture().replace("Example Alpha, Example Beta",
                                 "Example Alpha (special set), Example Beta", 1)
        result = self.make_review(response(html))
        self.assertIn("Example Alpha (special set)", result["editions"][0]["lineup"])
        self.assertIn("Comma, Band", result["editions"][1]["lineup"])
        self.assertNotIn("Comma", result["editions"][1]["lineup"])
        self.assertEqual(result["editions"][0]["possibleEditorialHolds"], 1)

    def test_count_report_never_logs_names(self):
        result = self.make_review(response())
        counts = review.counts(result)
        self.assertEqual(counts["observations"], 32)
        self.assertEqual(counts["distinctNames"], 4)
        self.assertNotIn("Example", json.dumps(counts))
        self.assertFalse(counts["publicationAllowed"])

    def test_changed_paragraph_even_with_matching_fingerprint_held(self):
        html = fixture().replace("</ul><h3>Édition 2024", "</ul><p>Replacement note</p><h3>Édition 2024", 1)
        with self.assertRaises(ValueError):
            self.make_review(response(html))

    def test_exclusive_deterministic_write(self):
        result = self.make_review(response())
        with tempfile.TemporaryDirectory() as root:
            a, b = Path(root) / "a.json", Path(root) / "b.json"
            review.write_review(a, result)
            review.write_review(b, result)
            self.assertEqual(a.read_bytes(), b.read_bytes())
            with self.assertRaises(FileExistsError):
                review.write_review(a, {"changed": True})
            self.assertEqual(a.read_bytes(), b.read_bytes())

    def test_quarantine_keeps_nominal_hash_stable_across_renderings(self):
        original = response()
        changed_render = response(fixture().replace("Example Alpha", "<b>Example Alpha</b>", 1))
        changed_token = response(fixture().replace("Example Alpha", "Example Other"))
        # Counts must remain exactly the separately reviewed fixture inventory.
        expected = {r["year"]: (r["dailyTokenCounts"], r["distinctTokens"],
                                r["possibleEditorialHolds"]) for r in probe.diagnostic(original, TODAY)["editions"]}
        with patch.object(review, "EXPECTED", expected), patch.object(review, "EXPECTED_DISTINCT", 4):
            a = review.build_review(original, TODAY, quarantine_render=True)
            b = review.build_review(changed_render, TODAY, quarantine_render=True)
            c = review.build_review(changed_token, TODAY, quarantine_render=True)
        self.assertNotEqual(a["sourceSha256"], b["sourceSha256"])
        self.assertEqual(a["nominalSha256"], b["nominalSha256"])
        self.assertNotEqual(a["nominalSha256"], c["nominalSha256"])
        self.assertEqual(a["schema"], review.QUARANTINE_SCHEMA)
        self.assertTrue(a["quarantineRender"])
        self.assertFalse(a["renderFingerprintMatched"])
        self.assertFalse(a["publicationAllowed"])
        self.assertEqual(a["approvalsProposed"], 0)

    def test_quarantine_does_not_weaken_inventory_or_revision(self):
        with self.assertRaises(ValueError):
            review.build_review(response(), TODAY, quarantine_render=True)
        with self.assertRaises(ValueError):
            review.build_review(response(revid=1), TODAY, quarantine_render=True)
