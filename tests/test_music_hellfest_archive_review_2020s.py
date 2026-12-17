"""Offline tests of the pinned 2022–2026 review and split-weekend contract."""
import datetime as dt
import hashlib
import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

from scripts import music_hellfest_archive_probe as probe
from scripts import music_hellfest_archive_review_2020s as review
from scripts.music_hellfest_archive_review import counts

TODAY = dt.date(2026, 12, 17)
def table(day):
    return '<table><tr><th>' + day + '</th></tr><tr><td>Example A</td></tr></table>'

HTML = table("Vendredi 17/06") * 2 + table("Jeudi 23/06") + '<table><tr><th>Other</th></tr></table>'
DATES = probe.EDITIONS_2020S[:2]
EXPECTED = ((0, DATES[0][0], 1, 0), (1, DATES[0][0], 1, 0), (2, DATES[1][0], 1, 0))

def body(html=HTML, revision=review.REVISION):
    return json.dumps({"parse": {"title": probe.TITLE_2020S,
                                 "revid": revision, "text": html}}).encode()

class ArchiveReview2020sTests(unittest.TestCase):
    def test_pinned_inventory(self):
        q = parse_qs(review.request_url().split("?", 1)[1])
        self.assertEqual(q["oldid"], ["242136769"])
        self.assertNotIn("page", q)
        self.assertEqual(q["maxlag"], ["5"])
        self.assertEqual(len(review.EXPECTED), 36)
        self.assertEqual(len(review.EXCLUDED), 6)
        self.assertEqual(sum(r[2] for r in review.EXPECTED), 994)
        self.assertEqual(sum(r[3] for r in review.EXPECTED), 216)
        self.assertEqual({r[1] for r in review.EXPECTED}, {a for a, _ in probe.EDITIONS_2020S})

    def test_separate_weekends_and_attributed_dedup(self):
        with patch.object(review, "HTML_SHA256", hashlib.sha256(HTML.encode()).hexdigest()), patch.object(review, "TABLE_COUNT", 4), patch.object(review, "EXPECTED", EXPECTED), patch.object(review, "EXCLUDED", (3,)), patch.object(probe, "EDITIONS_2020S", DATES):
            result = review.build_review(body(), TODAY)
            self.assertEqual([(r["startDate"], r["endDate"]) for r in result["editions"]], list(DATES))
            for row in result["editions"]:
                self.assertEqual(row["lineup"], ["Example A"])
                self.assertEqual(row["sourceLicense"], "CC-BY-SA-4.0")
                self.assertFalse(row["performanceVerified"])
                self.assertFalse(row["publicationAllowed"])
            self.assertEqual(counts(result)["distinctAcrossEditions"], 1)
            self.assertFalse(result["publicationAllowed"])
            self.assertEqual(result["approvalsProposed"], 0)

    def test_changed_revision_or_html_rejected(self):
        with patch.object(review, "HTML_SHA256", hashlib.sha256(HTML.encode()).hexdigest()):
            for payload in (body(revision=123), body(html=HTML + " ")):
                with self.assertRaises(ValueError):
                    review.build_review(payload, TODAY)

    def test_overlapping_inventory_and_wrong_weekend_rejected(self):
        with patch.object(review, "HTML_SHA256", hashlib.sha256(HTML.encode()).hexdigest()), patch.object(review, "TABLE_COUNT", 4), patch.object(probe, "EDITIONS_2020S", DATES):
            with patch.object(review, "EXPECTED", EXPECTED), patch.object(review, "EXCLUDED", (2, 3)):
                with self.assertRaises(ValueError):
                    review.build_review(body(), TODAY)
            with patch.object(review, "EXPECTED", ((0, DATES[1][0], 1, 0),) + EXPECTED[1:]), patch.object(review, "EXCLUDED", (3,)):
                with self.assertRaises(ValueError):
                    review.build_review(body(), TODAY)
