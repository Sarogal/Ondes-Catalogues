"""Offline guards for a pinned, count-only historical review."""
import datetime as dt
import hashlib
import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from scripts import music_hellfest_archive_probe as probe
from scripts import music_hellfest_archive_review as review

TODAY = dt.date(2026, 12, 17)
HTML = ("<table><tr><th></th><th>Vendredi 23/06</th></tr>"
        "<tr><td>12 h 5</td><td>Example A</td></tr></table>"
        "<table><tr><th></th><th>Samedi 24/06</th></tr>"
        "<tr><td>12 h 5</td><td>Example A</td></tr>"
        "<tr><td>13 h 5</td><td>Example B</td></tr></table>")
TABLES = ((0, 2006, 1, 0), (1, 2006, 2, 0))


def body(html=HTML, revision=review.REVISION):
    return json.dumps({"parse": {"title": probe.TITLE, "revid": revision,
                                 "text": html}}).encode()


class ArchiveReviewTests(unittest.TestCase):
    def test_request_pins_oldid(self):
        u = urlsplit(review.pinned_url())
        self.assertEqual((u.scheme, u.netloc, u.path),
                         ("https", "fr.wikipedia.org", "/w/api.php"))
        q = parse_qs(u.query)
        self.assertEqual(q["oldid"], [str(review.REVISION)])
        self.assertNotIn("page", q)
        self.assertEqual(q["maxlag"], ["5"])

    def test_review_deduplicates_and_counts_without_names(self):
        with patch.object(review, "HTML_SHA256", hashlib.sha256(HTML.encode()).hexdigest()), \
                patch.object(review, "TABLES", TABLES):
            result = review.build_review(body(), TODAY)
        self.assertEqual(len(result["editions"]), 1)
        edition = result["editions"][0]
        self.assertEqual(edition["lineup"], ["Example A", "Example B"])
        self.assertEqual(edition["sourceLicense"], "CC-BY-SA-4.0")
        self.assertFalse(edition["performanceVerified"])
        summary = review.counts(result)
        self.assertEqual(summary["distinctAcrossEditions"], 2)
        self.assertEqual(summary["editions"][0]["distinctNames"], 2)
        self.assertNotIn("Example", json.dumps(summary))
        self.assertFalse(summary["publicationAllowed"])
        self.assertEqual(summary["approvalsProposed"], 0)

    def test_revision_and_fingerprint_drift_fail_closed(self):
        with patch.object(review, "HTML_SHA256", hashlib.sha256(HTML.encode()).hexdigest()):
            for payload in (body(revision=review.REVISION + 1), body(html=HTML + " ")):
                with self.subTest(payload=payload), self.assertRaisesRegex(ValueError, "fingerprint"):
                    review.build_review(payload, TODAY)

    def test_inventory_drift_fail_closed_even_with_matching_hash(self):
        with patch.object(review, "HTML_SHA256", hashlib.sha256(HTML.encode()).hexdigest()), \
                patch.object(review, "TABLES", ((0, 2006, 1, 0),)):
            with self.assertRaisesRegex(ValueError, "inventory"):
                review.build_review(body(), TODAY)

    def test_cross_edition_count_dedup(self):
        result = {"source": "revision", "sourceSha256": "hash", "editions": [
            {"startDate": "2006-06-23", "lineup": ["Example A"], "heldCellsOrRows": 0},
            {"startDate": "2007-06-22", "lineup": ["Example A", "Example B"], "heldCellsOrRows": 1},
        ]}
        self.assertEqual(review.counts(result)["distinctAcrossEditions"], 2)
