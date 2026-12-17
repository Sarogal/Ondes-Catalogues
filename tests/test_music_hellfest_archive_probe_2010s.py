"""Offline guards for the second explicitly allowlisted archive decade."""
import datetime as dt
import json
import unittest
from urllib.parse import parse_qs, urlsplit

from scripts import music_hellfest_archive_probe as probe

TODAY = dt.date(2026, 12, 17)
HTML = ("<table><tr><th></th><th>Vendredi 18/06</th>"
        "<th>Samedi 19/06</th><th>Dimanche 20/06</th></tr>"
        "<tr><td>12 h 5</td><td>Example A</td><td>Example B</td>"
        "<td>Example C</td></tr></table>")


def response(title=probe.TITLE_2010S):
    return json.dumps({"parse": {"title": title, "revid": 12345678,
                                 "text": HTML}}).encode()


class ArchiveProbe2010sTests(unittest.TestCase):
    def test_exact_allowlisted_article(self):
        for decade, title in (("2000s", probe.TITLE), ("2010s", probe.TITLE_2010S)):
            u = urlsplit(probe.request_url(decade))
            self.assertEqual((u.scheme, u.netloc, u.path),
                             ("https", "fr.wikipedia.org", "/w/api.php"))
            self.assertEqual(parse_qs(u.query)["page"], [title])
        with self.assertRaises(ValueError):
            probe.request_url("https://example.com")

    def test_decade_title_mismatch_rejected(self):
        with self.assertRaises(ValueError):
            probe.response_snapshot(response(), "2000s")
        with self.assertRaises(ValueError):
            probe.response_snapshot(response(probe.TITLE), "2010s")

    def test_calendar_allowlist(self):
        self.assertEqual([int(a[:4]) for a, _ in probe.EDITIONS_2010S],
                         list(range(2010, 2020)))
        for start, end in probe.EDITIONS_2010S:
            a, b = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
            self.assertEqual((a.weekday(), b.weekday(), (b-a).days), (4, 6, 2))

    def test_real_format_synthetic_inventory_count_only(self):
        result = probe.inventory(response(), TODAY, "2010s")
        self.assertEqual(result["matched"], [{"table": 0, "year": 2010,
                         "layout": "shared_time_artist", "names": 3, "held": 0}])
        self.assertEqual(result["unknownTables"], 0)
        self.assertNotIn("Example", json.dumps(result))
        self.assertFalse(result["publicationAllowed"])
        self.assertEqual(result["approvalsProposed"], 0)
