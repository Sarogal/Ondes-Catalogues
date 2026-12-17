"""Network-free tests of the read-only MediaWiki archive probe."""
import datetime as dt
import json
import unittest
from urllib.parse import urlsplit, parse_qs

from scripts import music_hellfest_archive_probe as probe

TODAY = dt.date(2026, 12, 17)
HTML = ("<table><tr><th></th><th>Vendredi 23/06</th>"
        "<th>Samedi 24/06</th><th>Dimanche 25/06</th></tr>"
        "<tr><td>12 h 5</td><td>Example A</td><td>Example B</td>"
        "<td>Example C</td></tr></table>"
        "<table><tr><th>Other table</th></tr><tr><td>Unknown</td></tr></table>")


def response(**changes):
    return json.dumps({"parse": dict(title=probe.TITLE, revid=12345678,
                                     text=HTML, **{}) | changes}).encode()


class ArchiveProbeTests(unittest.TestCase):
    def test_exact_api_query(self):
        u = urlsplit(probe.request_url())
        self.assertEqual((u.scheme, u.netloc, u.path),
                         ("https", "fr.wikipedia.org", "/w/api.php"))
        q = parse_qs(u.query)
        self.assertEqual(q["page"], [probe.TITLE])
        self.assertEqual(q["prop"], ["text|revid"])
        self.assertEqual(q["maxlag"], ["5"])

    def test_revision_and_inventory_only(self):
        result = probe.inventory(response(), TODAY)
        self.assertEqual(result["source"], "https://fr.wikipedia.org/w/index.php?oldid=12345678")
        self.assertEqual(result["tables"], 2)
        self.assertEqual(result["unknownTables"], 1)
        self.assertEqual(result["matched"], [{"table": 0, "year": 2006,
                        "layout": "shared_time_artist", "names": 3, "held": 0}])
        self.assertNotIn("Example", json.dumps(result))
        self.assertFalse(result["publicationAllowed"])

    def test_bad_title_revision_and_html_rejected(self):
        for changes in ({"title":"Another article"}, {"revid":True},
                        {"revid":0}, {"text":None}, {"text":""}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                probe.response_snapshot(response(**changes))
        with self.assertRaises(ValueError):
            probe.response_snapshot(b'{"error":{"code":"maxlag"}}')
