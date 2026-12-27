import hashlib
import unittest
from datetime import date
from scripts.music_wacken_lineup_preview import SOURCE, preview_lineup

TODAY = date(2026, 12, 27)

def card(slug, label):
    return (f'<div class="card text-white"><a href="#/bandfilter/{slug}#artistdetail">'
            f'<h5 class="card-title text-center">{label}</h5>'
            '<div><img src="/image.png"></div>'
            '<div class="card-img-overlay">FIRST TIME</div></a></div>')


class WackenLineupTests(unittest.TestCase):
    def parse(self, html, **kwargs):
        return preview_lineup(kwargs.get("source", SOURCE), kwargs.get("edition", 2027),
                              kwargs.get("observed_on", TODAY), TODAY, html.encode())

    def test_extracts_only_artist_labels_and_preserves_distinct_slugs(self):
        html = (card("first", "Example &amp; Band") + card("first", "Example &amp; Band")
                + card("second", "Example &amp; Band") + '<a href="/tickets">Tickets</a>')
        report = self.parse(html)
        self.assertEqual([x["label"] for x in report["rows"]], ["Example & Band"] * 2)
        self.assertEqual([x["sourceArtistSlug"] for x in report["rows"]], ["first", "second"])
        self.assertEqual(report["documentSha256"], hashlib.sha256(html.encode()).hexdigest())
        self.assertTrue(report["labelsVerifiedAgainstDocument"])
        self.assertTrue(all(x["requiresIdentityReview"] for x in report["rows"]))
        for key in ("sourceAuthenticated", "editionVerified", "performanceVerified", "publicationAllowed"):
            self.assertIs(report[key], False)
        self.assertEqual(report["approvalsProposed"], 0)

    def test_rejects_empty_conflicting_and_malformed_cards(self):
        for html in ("<h1>Page not found</h1>", card("one", "One") + card("one", "Two"),
                     card("one", ""), card("one", "One").replace("</a>", ""),
                     card("one", "One").replace("card-title", "unknown"),
                     card("one", "<em>One</em>"), card("one", "One") * 501):
            with self.subTest(html=html[:100]), self.assertRaises(ValueError):
                self.parse(html)

    def test_rejects_invalid_source_edition_and_future_observation(self):
        for kwargs in ({"source": SOURCE + "?anything"}, {"edition": 1989},
                       {"observed_on": date(2026, 12, 28)}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.parse(card("one", "One"), **kwargs)

    def test_special_show_badges_are_not_artist_names(self):
        # Observed live markup 2026-12-27: three secondary h5 elements.
        # Synthetic labels preserve the structure, not the actual roster.
        def with_badge(slug, label, badge):
            return card(slug, label).replace(
                "FIRST TIME", '<h5 class="card-title special-band-badge">'
                + badge + '</h5>')
        html = (with_badge("first", "Example", "Anniversary")
                + with_badge("second", "Another", "featuring Guest")
                + with_badge("third", "Third", "Special Show"))
        report = self.parse(html)
        self.assertEqual([r["label"] for r in report["rows"]],
                         ["Example", "Another", "Third"])
        self.assertFalse(report["publicationAllowed"])
        self.assertEqual(report["approvalsProposed"], 0)

    def test_rejects_badge_before_primary_or_ambiguous_second_heading(self):
        badge = '<h5 class="card-title special-band-badge">Special</h5>'
        good = card("one", "One")
        for invalid in (
                good.replace('<h5 class="card-title text-center">', badge + '<h5 class="card-title text-center">'),
                good.replace("FIRST TIME", badge + badge),
                good.replace("FIRST TIME", '<h5 class="card-title text-center">Second</h5>'),
                good.replace("FIRST TIME", '<h5 class="card-title special-band-badge"><em>Special</em></h5>'),
                good.replace("FIRST TIME", '<h5 class="card-title special-band-badge text-center">Special</h5>')):
            with self.subTest(html=invalid), self.assertRaises(ValueError):
                self.parse(invalid)

    def test_malformed_artist_link_does_not_silently_truncate_inventory(self):
        with self.assertRaises(ValueError):
            self.parse(card("one", "One") + card("unknown%2Fslug", "Other"))
