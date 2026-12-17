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


    def test_shared_time_2006_layout(self):
        html = ("<table><tr><th></th><th>Vendredi 23/06</th>"
                "<th>Samedi 24/06</th><th>Dimanche 25/06</th></tr>"
                "<tr><td>0 h 30 &gt; ?</td><td>Example A</td>"
                "<td>Example B</td><td>Example C</td></tr>"
                "<tr><td>23 h 0 &gt; 23 h 45</td><td>Example D</td>"
                "<td>Set annulé, pas de remplaçant</td><td>Example E</td></tr>"
                "<tr><td>invalid time</td><td>Not admitted</td>"
                "<td>Not admitted either</td><td>Not admitted 3</td></tr></table>")
        r = run(html, layout="shared_time_artist", start="2006-06-23",
                end="2006-06-25")
        self.assertEqual(r["lineup"], ["Example A", "Example B", "Example C",
                                       "Example D", "Example E"])
        self.assertEqual(r["heldCellsOrRows"], 2)

    def test_single_digit_minutes_in_alternating_layout(self):
        html = TABLE.replace("12 h 00 &gt; 12 h 30", "11 h 5 &gt; 12 h 0")
        self.assertEqual(run(html)["lineup"], ["Example Band", "Replacement Band"])
        for bad in ("25 h 0", "11 h 75", "11 h 000"):
            with self.subTest(bad=bad):
                self.assertEqual(run(TABLE.replace("12 h 00 &gt; 12 h 30", bad))["lineup"],
                                 ["EXAMPLE BAND", "Replacement Band"])

    def test_wrong_weekday_and_duplicate_day_rejected(self):
        for html in (TABLE.replace("Vendredi 18/06", "Jeudi 18/06"),
                     TABLE.replace("Samedi 19/06", "Vendredi 18/06")):
            with self.subTest(html=html), self.assertRaises(ValueError):
                run(html)

    def test_hidden_and_cancellation_text_held(self):
        for hidden in ('<span hidden>Replacement Band</span>',
                       '<span aria-hidden="true">Replacement Band</span>',
                       '<span style="display: none">Replacement Band</span>',
                       '<script>Replacement Band</script>',
                       'Set annulé, pas de remplaçant'):
            with self.subTest(hidden=hidden):
                r = run(TABLE.replace("Replacement Band", hidden))
                self.assertEqual(r["lineup"], ["Example Band"])
                self.assertEqual(r["heldCellsOrRows"], 4)

    def test_shared_header_is_not_a_free_form_column(self):
        html = ("<table><tr><th>Scène principale</th>"
                "<th>Vendredi 18/06</th></tr>"
                "<tr><td>11 h 5</td><td>Example A</td></tr></table>")
        with self.assertRaises(ValueError):
            run(html, layout="shared_time_artist")
