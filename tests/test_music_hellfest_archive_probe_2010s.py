"""Offline guards for the second explicitly allowlisted archive decade."""
import datetime as dt
import json
import unittest
from urllib.parse import parse_qs, urlsplit

from scripts import music_hellfest_archive_probe as probe

TODAY = dt.date(2026, 12, 17)
HTML = ("<h2>Édition 2010</h2><table><tr><th></th><th>Vendredi 18/06</th>"
        "<th>Samedi 19/06</th><th>Dimanche 20/06</th></tr>"
        "<tr><td>12 h 5</td><td>Example A</td><td>Example B</td>"
        "<td>Example C</td></tr></table>")


def response(title=probe.TITLE_2010S, html=HTML):
    return json.dumps({"parse": {"title": title, "revid": 12345678,
                                 "text": html}}).encode()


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


    def test_calendar_collision_resolved_only_by_explicit_edition(self):
        table = HTML[HTML.index("<table>"):].replace("18/06", "17/06").replace(
            "19/06", "18/06").replace("20/06", "19/06")
        html = ("<h2><span>Édition 2011</span></h2><h3>Mainstage</h3>" + table
                + "<h2>Édition 2016</h2>" + table)
        result = probe.inventory(response(html=html), TODAY, "2010s")
        self.assertEqual([x["year"] for x in result["matched"]], [2011, 2016])
        self.assertEqual(result["resolvedByHeading"], 2)
        self.assertEqual(result["ambiguousTables"], 0)

    def test_heading_conflict_and_missing_context_never_guessed(self):
        table = HTML[HTML.index("<table>"):]
        html = ("<h2>Édition 2011</h2>" + table + "<h2>Autres tableaux</h2>" + table
                + "<h2><span hidden>Édition 2010</span></h2>" + table)
        result = probe.inventory(response(html=html), TODAY, "2010s")
        self.assertEqual(result["matched"], [])
        self.assertEqual([x["reason"] for x in result["unresolved"]],
                         ["heading_calendar_conflict", "missing_edition_heading",
                          "missing_edition_heading"])
        self.assertEqual(result["unresolved"][0]["candidateYears"], [2010])
        self.assertEqual(result["unknownTables"], 1)
        self.assertEqual(result["ambiguousTables"], 2)
        self.assertNotIn("Example", json.dumps(result))
