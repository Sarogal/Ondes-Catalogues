"""Offline guards for the third explicitly allowlisted Hellfest archive."""
import datetime as dt
import json
import unittest
from urllib.parse import parse_qs, urlsplit

from scripts import music_hellfest_archive_probe as probe

TODAY = dt.date(2026, 12, 17)
def table(day):
    return ('<table><tr><th></th><th>' + day + '</th></tr>'
            '<tr><td>12 h 5</td><td>Example Artist</td></tr></table>')

def body(html, title=probe.TITLE_2020S):
    return json.dumps({"parse": {"title": title, "revid": 12345678, "text": html}}).encode()

class ArchiveProbe2020sTests(unittest.TestCase):
    def test_exact_source_and_closed_calendar(self):
        u = urlsplit(probe.request_url("2020s"))
        self.assertEqual((u.scheme, u.netloc, u.path), ("https", "fr.wikipedia.org", "/w/api.php"))
        self.assertEqual(parse_qs(u.query)["page"], [probe.TITLE_2020S])
        self.assertEqual(probe.EDITIONS_2020S, (
            ("2022-06-17", "2022-06-19"), ("2022-06-23", "2022-06-26"),
            ("2023-06-15", "2023-06-18"), ("2024-06-27", "2024-06-30"),
            ("2025-06-19", "2025-06-22"), ("2026-06-18", "2026-06-21")))
        with self.assertRaises(ValueError):
            probe.response_snapshot(body("", probe.TITLE_2010S), "2020s")

    def test_two_weekends_are_not_one_continuous_edition(self):
        html = ("<h2>Édition 2022</h2>" + table("Vendredi 17/06")
                + table("Jeudi 23/06") + table("Mardi 21/06"))
        result = probe.inventory(body(html), TODAY, "2020s")
        self.assertEqual([x["startDate"] for x in result["matched"]],
                         ["2022-06-17", "2022-06-23"])
        self.assertEqual(result["unknownTables"], 1)
        self.assertNotIn("Example Artist", json.dumps(result))
        self.assertFalse(result["publicationAllowed"])
        self.assertEqual(result["approvalsProposed"], 0)

    def test_missing_conflicting_cancelled_and_future_headings_are_held(self):
        t = table("Jeudi 18/06")
        html = (t + "<h2>Édition 2020</h2>" + t + "<h2>Édition 2021</h2>" + t
                + "<h2>Édition 2027</h2>" + t + "<h2>Édition 2024</h2>" + t
                + "<h2>Édition 2026</h2>" + t)
        result = probe.inventory(body(html), TODAY, "2020s")
        self.assertEqual(len(result["matched"]), 1)
        self.assertEqual(result["matched"][0]["year"], 2026)
        self.assertEqual(len(result["unresolved"]), 5)

    def test_future_date_not_admitted(self):
        result = probe.inventory(body("<h2>Édition 2026</h2>" + table("Jeudi 18/06")),
                                 dt.date(2025, 12, 17), "2020s")
        self.assertEqual(result["matched"], [])
