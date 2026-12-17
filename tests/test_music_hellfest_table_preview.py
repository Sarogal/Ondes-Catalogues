"""Offline historical extraction: no network or publication authority."""
import datetime as dt
import hashlib
import unittest

from scripts import music_hellfest_table_preview as preview

REVISION = "https://fr.wikipedia.org/w/index.php?oldid=12345678"
DAY = dt.date(2026, 12, 17)
TABLE = """<table><tr><th colspan="2">Vendredi 18/06</th>
<th colspan="2">Samedi 19/06</th></tr>
<tr><td>12 h 00 &gt; 12 h 30</td><td>Example Band<sup>[1]</sup></td>
<td>13:00 – 13:30</td><td><s>Cancelled Band</s>Replacement Band</td></tr>
<tr><td>14 h 00</td><td><del>Cancelled Alone</del></td>
<td>15 h 00</td><td>Unknown<br>Other</td></tr>
<tr><td>16 h 00</td><td>EXAMPLE BAND</td><td>17 h 00</td><td>TBA</td></tr></table>"""


def run(html=TABLE, **kw):
    args = dict(tables=[0], layout="time_artist", start="2010-06-18",
                end="2010-06-20", revision=REVISION, today=DAY)
    args.update(kw)
    return preview.extract(html.encode(), **args)


class HistoricalTablePreviewTests(unittest.TestCase):
    def test_times_citations_cancellations_and_duplicate_names(self):
        r = run()
        self.assertEqual(r["lineup"], ["Example Band", "Replacement Band"])
        self.assertEqual(r["heldCellsOrRows"], 3)
        self.assertFalse(r["publicationAllowed"])
        self.assertFalse(r["performanceVerified"])
        self.assertTrue(r["requiresEditorialReview"])
        self.assertEqual(r["sourceLicense"], "CC-BY-SA-4.0")
        self.assertEqual(r["sourceSha256"], hashlib.sha256(TABLE.encode()).hexdigest())

    def test_artist_only_layout(self):
        html = ("<table><tr><th>Vendredi 18/06</th><th>Samedi 19/06</th></tr>"
                "<tr><td>Example A</td><td><strike>Old</strike>Example B</td></tr>"
                "<tr><td colspan='2'>Ambiguous</td></tr></table>")
        r = run(html, layout="artist_only")
        self.assertEqual(r["lineup"], ["Example A", "Example B"])
        self.assertEqual(r["heldCellsOrRows"], 1)

    def test_source_revision_and_cancelled_year_required(self):
        for args in (
            {"revision": "https://fr.wikipedia.org/wiki/Hellfest"},
            {"revision": "https://other.example/w/index.php?oldid=123"},
            {"start": "2020-06-18", "end": "2020-06-20"},
            {"start": "2021-06-18", "end": "2021-06-20"},
            {"today": dt.date(2010,6,20)},
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                run(**args)

    def test_wrong_table_layout_and_day_fail_closed(self):
        for args in ({"tables":[1]}, {"tables":[0,0]}, {"layout":"artist_only"},
                     {"start":"2010-06-19"}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                run(**args)
        with self.assertRaises(ValueError):
            run(TABLE.replace("Vendredi 18/06", "Scène principale"))

    def test_no_guessing_from_non_time_cell_or_spanning_rows(self):
        r = run(TABLE.replace("12 h 00 &gt; 12 h 30", "Doors open"))
        self.assertEqual(r["lineup"], ["EXAMPLE BAND", "Replacement Band"])
        self.assertNotIn("Doors open", r["lineup"])

    def test_css_strikethrough_is_held(self):
        r = run(TABLE.replace("Replacement Band", '<span style="text-decoration: line-through">Replacement Band</span>'))
        self.assertEqual(r["lineup"], ["Example Band"])
        self.assertEqual(r["heldCellsOrRows"], 4)
