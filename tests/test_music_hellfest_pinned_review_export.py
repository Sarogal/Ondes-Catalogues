"""Offline guards for pinned, attributed review export."""
import datetime as dt
import hashlib
import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from scripts import music_hellfest_pinned_review_export as export
from scripts import music_hellfest_archive_probe as probe

TODAY = dt.date(2026, 12, 17)
HEADER = "<table><tr><th></th><th>Vendredi 23/06</th><th>Samedi 24/06</th><th>Dimanche 25/06</th></tr>"
HTML = (HEADER + "<tr><td>12 h 5</td><td>Example A</td><td>Example B</td><td>TBA</td></tr></table>"
        + HEADER + "<tr><td>12 h 5</td><td>EXAMPLE A</td><td>Example C</td><td>Example D</td></tr></table>")
EXPECTED = ((2006, 0, 2, 1), (2006, 1, 3, 0))


def response(html=HTML, revision=export.REVISION):
    return json.dumps({"parse": {"title": probe.TITLE, "revid": revision,
                                 "text": html}}).encode()


class PinnedExportTests(unittest.TestCase):
    def test_exact_revision_not_latest(self):
        query = parse_qs(urlsplit(export.request_url()).query)
        self.assertEqual(query["oldid"], [str(export.REVISION)])
        self.assertNotIn("page", query)
        self.assertEqual(query["maxlag"], ["5"])

    def test_deduplicate_across_tables_without_losing_counts(self):
        rows = export.assemble(HTML.encode(), today=TODAY, expected=EXPECTED)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["lineup"], ["Example A", "Example B", "Example C", "Example D"])
        self.assertEqual(rows[0]["tableObservations"], 5)
        self.assertEqual(rows[0]["heldCellsOrRows"], 1)
        self.assertEqual(rows[0]["selectedTables"], [0, 1])
        self.assertFalse(rows[0]["performanceVerified"])

    def test_revision_and_digest_mismatch_hold(self):
        for body in (response(), response(revision=123), response(HTML + " ")):
            with self.assertRaises(ValueError):
                export.review_export(body, TODAY)

    def test_table_inventory_change_held(self):
        for expected in (((2006, 0, 3, 1), (2006, 1, 3, 0)),
                         ((2006, 0, 2, 1),), ((2006, 1, 2, 1), (2006, 0, 3, 0))):
            with self.assertRaises(ValueError):
                export.assemble(HTML.encode(), today=TODAY, expected=expected)

    def test_license_and_review_only_contract(self):
        with patch.object(export, "HTML_SHA256", hashlib.sha256(HTML.encode()).hexdigest()), \
                patch.object(export, "EXPECTED", EXPECTED), \
                patch.object(probe, "EDITIONS", (("2006-06-23", "2006-06-25"),)):
            result = export.review_export(response(), TODAY)
        self.assertEqual(result["sourceLicense"], "CC-BY-SA-4.0")
        self.assertTrue(result["licenseUrl"].startswith("https://creativecommons.org/"))
        self.assertTrue(result["attribution"])
        self.assertEqual(result["source"], export.SOURCE)
        self.assertTrue(result["requiresEditorialReview"])
        self.assertFalse(result["publicationAllowed"])
        self.assertEqual(result["approvalsProposed"], 0)
