import datetime as dt
import unittest

from scripts import music_alcatraz_archive_reader as reader

TODAY = dt.date(2027, 1, 1)


def card(year, roster):
    return (f'<div class="card card-primary mb-3 d-block"><div class="card-body">'
            f'<h2 class="card-title">{year}</h2><p class="card-text small">'
            f'{roster}</p></div></div>')


class AlcatrazReaderTests(unittest.TestCase):
    def test_multiple_years_linked_and_plain_preserve_dates_and_labels(self):
        html = (card(2026, '<a href="/en/bands/a">Band A</a> / <a href="/en/bands/b">Band B</a> / ')
                + card(2020, "") + card(2008, "Band A / AC/DC / Öther &amp; Sons")
                + card(2027, "Future Band / Future Two")
                + '<footer><p>Tickets / Sponsors</p></footer>')
        self.assertEqual(reader.editions(html, TODAY),
                         {2008: ["Band A", "AC/DC", "Öther & Sons"],
                          2026: ["Band A", "Band B"]})

    def test_exact_duplicates_only(self):
        self.assertEqual(reader.editions(card(2024, "Band / BAND / Band / Other"), TODAY),
                         {2024: ["Band", "BAND", "Other"]})

    def test_hidden_and_unrelated_sections_are_not_rosters(self):
        html = ('<nav>' + card(2025, "Nav A / Nav B") + '</nav>'
                '<script>var x = "not a band";</script><h2>2024</h2><p>Fake / Fake2</p>'
                + card(2023, "Real A / Real B"))
        self.assertEqual(reader.editions(html, TODAY), {2023: ["Real A", "Real B"]})

    def test_invalid_or_duplicate_year_holds_whole_document(self):
        for bad in (card(2007, "A / B"), card("2024 edition", "A / B"),
                    card(2023, "A / B"), card(2024, "")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                reader.editions(card(2023, "Real A / Real B") + bad, TODAY)

    def test_layout_drift_truncation_or_hidden_payload_holds(self):
        base = card(2025, "Band A / Band B")
        for bad in (base.replace("card-text", "other"), base[:-12],
                    base.replace("Band A", "<script>Fake</script>Band A"),
                    base.replace("Band A", "<div>Fake</div>Band A"),
                    card(2025, "Only one label"), card(2025, "Band A / / Band B")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                reader.editions(bad, TODAY)

    def test_caps_and_no_completed_editions(self):
        for bad in ("x" * (reader.MAX_HTML + 1), card(2027, "A / B"),
                    card(2020, ""), card(2022, "A" * 161 + " / B")):
            with self.subTest(length=len(bad)), self.assertRaises(ValueError):
                reader.editions(bad, TODAY)
