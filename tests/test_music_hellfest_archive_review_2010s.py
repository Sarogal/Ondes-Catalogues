"""Synthetic-only tests for the pinned 2010s main-program review."""
import datetime as dt
import hashlib
import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

from scripts import music_hellfest_archive_probe as probe
from scripts import music_hellfest_archive_review_2010s as review
from scripts.music_hellfest_archive_review import counts

TODAY = dt.date(2026, 12, 17)
TABLE = ('<table><tr><th colspan="2">Vendredi 18/06</th></tr>'
         '<tr><td>12 h 5</td><td>Example A</td></tr></table>')
HTML = TABLE + TABLE + '<table><tr><th>Other</th></tr></table>'
EXPECTED = ((0, 2010, 1, 0), (1, 2010, 1, 0))


def body(html=HTML, revision=review.REVISION):
    return json.dumps({"parse": {"title": probe.TITLE_2010S,
                                 "revid": revision, "text": html}}).encode()


class ArchiveReview2010sTests(unittest.TestCase):
    def test_exact_pinned_request(self):
        q = parse_qs(review.request_url().split("?", 1)[1])
        self.assertEqual(q["oldid"], [str(review.REVISION)])
        self.assertNotIn("page", q)
        self.assertEqual(q["maxlag"], ["5"])

    def test_actual_inventory_contract(self):
        self.assertEqual(len(review.EXPECTED), 56)
        self.assertEqual(len(review.EXCLUDED), 7)
        self.assertEqual(sum(row[2] for row in review.EXPECTED), 1434)
        self.assertEqual(sum(row[3] for row in review.EXPECTED), 82)

    def test_dedup_excluded_tables_and_license(self):
        with patch.object(review, "HTML_SHA256", hashlib.sha256(HTML.encode()).hexdigest()), \
                patch.object(review, "TABLE_COUNT", 3), \
                patch.object(review, "EXPECTED", EXPECTED), \
                patch.object(review, "EXCLUDED", (2,)), \
                patch.object(probe, "EDITIONS_2010S", (("2010-06-18", "2010-06-20"),)):
            r = review.build_review(body(), TODAY)
            self.assertEqual(r["editions"][0]["lineup"], ["Example A"])
            self.assertEqual(r["excludedTables"], [2])
            self.assertEqual(r["editions"][0]["sourceLicense"], "CC-BY-SA-4.0")
            self.assertFalse(r["publicationAllowed"])
            self.assertNotIn("Example", json.dumps(counts(r)))
            self.assertEqual(counts(r)["distinctAcrossEditions"], 1)

    def test_changed_revision_or_html_rejected(self):
        with patch.object(review, "HTML_SHA256", hashlib.sha256(HTML.encode()).hexdigest()):
            for payload in (body(revision=123), body(html=HTML + " ")):
                with self.assertRaises(ValueError):
                    review.build_review(payload, TODAY)

    def test_bad_inventory_rejected(self):
        with patch.object(review, "HTML_SHA256", hashlib.sha256(HTML.encode()).hexdigest()), \
                patch.object(review, "TABLE_COUNT", 3), \
                patch.object(review, "EXPECTED", EXPECTED), \
                patch.object(review, "EXCLUDED", (1, 2)):
            with self.assertRaises(ValueError):
                review.build_review(body(), TODAY)
