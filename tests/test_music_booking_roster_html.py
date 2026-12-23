"""Fixture reflects observed main/band-grid/card structure, with synthetic facts."""
import datetime as dt
import hashlib
import unittest

from scripts import music_booking_roster_html as reader
from scripts import music_booking_roster_discovery as discovery

DAY = dt.date(2026,12,23)


class Index:
    def lookup(self,name):
        return {"status":"unknown","identityKey":None,
                "requiresIndependentEventIdentity":True,"eventPublicationAllowed":False}


def card(name="Example",slug="example",genre="Black metal",flag="Belgium",ext="png"):
    return ('<li class="bill-row band-card fx-in"><a href="bands/'+slug+'.html">'
            '<span class="band-card__media"><img class="band-card__photo" src="photo.webp">'
            '<img class="band-card__logo" src="assets/img/bands/'+slug+'-logo.'+ext+'"></span>'
            '<span class="band-card__name">'+name+' <img class="flag" alt="'+flag+'"></span>'
            '<span class="band-card__style">'+genre+'</span>'
            '<span class="band-card__where">Somewhere – Since 2013</span></a></li>')


def page(cards):
    return ('<!doctype html><header><a href="bands/ignored.html">Ignored</a></header>'
            '<main id="main"><h1>Roster</h1><p>999 bands</p>'
            '<ul class="band-grid">'+cards+'</ul></main>'
            '<footer><a href="bands/ignored.html">Ignored footer</a></footer>')


class BookingRosterHtmlTests(unittest.TestCase):
    def parse(self,html,**changes):
        args = dict(source_url=discovery.ROSTER_URL,observed_on=DAY,today=DAY,name_index=Index())
        args.update(changes)
        return reader.preview_html(html,**args)

    def test_real_structure_ignores_footer_photos_and_announced_total(self):
        html = page(card(name="Band &amp; Name")+card(name="Second",slug="second",ext="webp"))
        out = self.parse(html)
        self.assertEqual(out["sourceSha256"],hashlib.sha256(html.encode()).hexdigest())
        self.assertEqual(out["plan"]["distinctProfileUrls"],2)
        first = out["profileHints"][0]
        self.assertEqual(first["name"],"Band & Name")
        self.assertEqual(first["countryHints"],["Belgium"])
        self.assertEqual(first["genreHintText"],"Black metal")
        self.assertTrue(first["logoCandidateUrl"].endswith("example-logo.png"))
        self.assertFalse(out["artistIdentityVerified"])
        self.assertFalse(out["rightsCleared"])
        self.assertEqual(out["plan"]["admissionsAdded"],0)

    def test_multiple_flags_and_optional_hints(self):
        html = card().replace('alt="Belgium">','alt="Belgium"><img class="flag" alt="France">')
        self.assertEqual(self.parse(page(html))["profileHints"][0]["countryHints"],["Belgium","France"])
        html = card().replace('<span class="band-card__style">Black metal</span>','')
        self.assertIsNone(self.parse(page(html))["profileHints"][0]["genreHintText"])

    def test_missing_grid_truncated_cards_duplicate_conflicts_fail_closed(self):
        for html in (page(""),page(card()).replace("band-grid","other"),
                     page(card())[:-100],page(card()).replace("</a></li>","</li>"),
                     page(card()+card(genre="Other")),page(card()*101)):
            with self.subTest(html=html[:100]), self.assertRaises(ValueError):
                self.parse(html)
        out = self.parse(page(card()+card()))
        self.assertEqual(out["plan"]["duplicateObservations"],1)
        self.assertEqual(len(out["profileHints"]),1)

    def test_wrong_origin_external_urls_and_false_roster_rejected(self):
        for html in (page(card()).replace('href="bands/example.html"','href="https://evil.example/bands/example.html"'),
                     page(card()).replace('src="assets/img/bands/example-logo.png"','src="//evil.example/logo.png"'),
                     page(card()).replace('href="bands/example.html"','href="bands/../bands/example.html"'),
                     page(card()).replace('class="band-card__name"','class="other"')):
            with self.assertRaises(ValueError):
                self.parse(html)
        with self.assertRaises(ValueError):
            self.parse(page(card()),source_url="https://generalist.example/roster")


if __name__ == "__main__":
    unittest.main()
