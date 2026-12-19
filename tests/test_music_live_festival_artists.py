import datetime as dt
import json
import unittest

from automation.concerts import festival_live_artists as live
from automation.concerts import festival_music_encyclopedia as seed

DAY = dt.date(2026, 12, 19)
URL = "https://hellfest.fr/"
FEST = dict(slug="hellfest", startDate="2027-06-17", lineup=["Example"])
ART = {"@type": "MusicGroup", "name": "Example", "genre": ["Doom", "Metal"],
       "countryOfOrigin": {"name": "France"}, "logo": {"url": "/example.png"}}


def page(artist, start="2027-06-17"):
    event = {"@type": "MusicEvent", "startDate": start, "performer": [artist],
             "image": "/poster.jpg", "logo": "/festival.png"}
    return '<script type="application/ld+json">' + json.dumps(event) + '</script>'


class LiveFestivalArtists(unittest.TestCase):
    def test_roundtrip(self):
        rows = live.collect(page(ART), URL, FEST, DAY)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["genreLabel"], "Doom / Metal")
        self.assertEqual(rows[0]["countryLabel"], "France")
        self.assertEqual(rows[0]["logoUrls"], [URL + "example.png"])
        self.assertEqual(live.merge(rows, rows, DAY), rows)
        festivals = {"schema": 1, "festivals": [FEST]}
        report = seed.build({"schema": seed.ENCYCLOPEDIA, "artists": {},
            "publicationAllowed": False, "approvalsProposed": 0}, festivals, DAY)
        watch = {"schema": "grossesondes.source-watch.v1", live.FIELD: rows}
        live.attach(report, festivals, watch, DAY)
        row = report["festivalNames"][seed.stable_name_key("Example")]
        self.assertEqual(row[live.FIELD], rows)
        self.assertFalse(row["publicationAllowed"])
        self.assertFalse(row["genreAuthenticated"])
        self.assertNotIn("futureConcertResearchEnabled", row)
        live.attach(report, {"festivals": []}, watch, DAY)
        self.assertNotIn(live.FIELD, row)

    def test_wrong_event_artist_and_site(self):
        self.assertFalse(live.collect(page(ART, "2026-06-17"), URL, FEST, DAY))
        self.assertFalse(live.collect(page(dict(ART, name="Other")), URL, FEST, DAY))
        self.assertFalse(live.collect(page(ART), "https://example.org/", FEST, DAY))
        artist = {"@type": "MusicGroup", "name": "Example", "image": "/photo.jpg"}
        self.assertFalse(live.collect(page(artist), URL, FEST, DAY))

    def test_artist_link_logo_requires_explicit_attribution(self):
        html = '<a href="/artiste/example">Example<img alt="Logo Example" src="/logo.png"></a>'
        self.assertEqual(live.collect(html, URL, FEST, DAY)[0]["logoUrls"], [URL + "logo.png"])
        self.assertFalse(live.collect(html.replace("Logo Example", "Example"), URL, FEST, DAY))
        self.assertFalse(live.collect(html.replace("Logo Example", "Logo Other"), URL, FEST, DAY))

    def test_conflicting_styles_do_not_pick_a_winner(self):
        html = page(ART) + page(dict(ART, genre="Punk"))
        row, = live.collect(html, URL, FEST, DAY)
        self.assertNotIn("genreLabel", row)
        self.assertIn("countryLabel", row)
