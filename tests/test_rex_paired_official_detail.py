"""Synthetic fixture based on the public Rex agenda/detail relationship."""
import unittest
import copy
import datetime as dt
from automation.concerts import dynamic_osm_official_proposals as pipeline
from scripts import concert_dynamic_existing_venue as identity
from scripts import concerts_cloud_sync as publisher
import test_concerts_osm_official_single_source as fixture
from automation.concerts import rex_paired_official_recheck as rex

URL = rex.AGENDA.replace("rendez-vous/", "concert-a-et-b/")
VENUE = {"id": "le-rex-toulouse", "name": "Le Rex", "city": "Toulouse",
         "address": "15 avenue Honoré Serres", "postalCode": "31000"}
WHEN = "2027-04-29"
FOOTER = '<div id="Footer"><ul id="FooterInfo"><li><p class="addr">15 avenue Honoré Serres<br>31000 Toulouse</p></li></ul></div>'

def row(date="jeu 29 avril 2027", url=URL, title="Band A & Band B & Guest"):
    return ('<li><a href="'+url+'">'+date+' - 19H30 '+title+
            ' (black-metal|metal)</a><a href="'+url+'">live</a></li>')

def agenda(*rows):
    return '<html><body><ul id="SpectaclesList">'+''.join(rows)+'</ul>'+FOOTER+'</body></html>'

def detail(credits="✘ BAND A (Black metal - France)<br>✘ BAND B (Metal - France)"):
    return ("<html><head><title>Programmation - LE REX</title></head><body>"
            '<div id="Header"><h1><img alt="LE REX"></h1></div>'
            '<div id="SpectacleDetail"><div id="InfosW"><a class="live">Live</a></div>'
            '<p class="date_concert hidden"><span class="date_list">jeu 29 avril 2027 - 19H30</span></p>'
            '<h2 class="hidden"><strong>Band A &amp; Band B &amp; Guest</strong></h2>'
            '<p id="Styles">Black Metal, Metal</p><div>'+credits+
            "</div></div>"+FOOTER+"</body></html>")

class RexPairedProofTests(unittest.TestCase):
    def verify(self, listing=None, body=None, date=WHEN, venue=VENUE, url=URL):
        return rex.verify(agenda(row()) if listing is None else listing,
                          detail() if body is None else body, url, date, venue)

    def test_exact_fresh_agenda_and_complete_named_detail(self):
        self.assertEqual(self.verify(), (["BAND A", "BAND B"], ["black-metal", "metal"]))

    def test_stale_rescheduled_date_and_concurrent_dates_refused(self):
        self.assertIsNone(self.verify(date="2027-01-26"))
        self.assertIsNone(self.verify(listing=agenda(row(), row("mar 26 janvier 2027"))))

    def test_safe_scope_and_exact_link(self):
        self.assertIsNone(self.verify(listing=agenda(row(url=URL+"other"))))
        self.assertIsNone(self.verify(venue=dict(VENUE, id="other")))
        self.assertIsNone(self.verify(url=URL+"?date=2027-04-29"))
        self.assertIsNone(self.verify(listing=agenda(row()).replace(
            'id="SpectaclesList"', 'id="SpectaclesList" hidden')))
        self.assertIsNone(self.verify(listing=agenda(row()).replace(
            '<li><a', '<li class="hidden"><a', 1)))
        self.assertIsNone(self.verify(body=detail().replace(
            'id="SpectacleDetail"', 'id="SpectacleDetail" hidden')))

    def test_full_lineup_required_no_hidden_or_extra_artist(self):
        for credits in ("✘ BAND A (Black metal - France)",
                        "✘ BAND A (Black metal - France)<br><span hidden>✘ BAND B (Metal - France)</span>",
                        "✘ BAND A (Black metal - France)<br>✘ BAND B (Metal - France)<br>✘ BAND C (Metal - France)"):
            with self.subTest(credits=credits):
                self.assertIsNone(self.verify(body=detail(credits)))

    def test_conflicting_location_genre_status_and_detail_date(self):
        b=detail()
        for bad in (b.replace("15 avenue", "16 avenue"),
                    b.replace("Black Metal, Metal", "Jazz, Pop"),
                    b.replace('<a class="live">', '<p>Annulé</p><a class="live">'),
                    b.replace("jeu 29 avril 2027", "mar 26 janvier 2027")):
            self.assertIsNone(self.verify(body=bad))

class RexPipelineTests(unittest.TestCase):
    def test_producer_and_fresh_publisher_replay(self):
        catalogue = copy.deepcopy(fixture.BASE)
        venue = next(v for v in catalogue["venues"] if v["id"] == VENUE["id"])
        venue.update(VENUE)
        today = dt.date(2026, 12, 20)
        registry = fixture.registry(source="agenda_officiel_rex_genre",
                                    venue="Le Rex", city="Toulouse", url=URL)
        candidate = registry["items"]["new-unique"]["candidate"]
        candidate.update(date=WHEN, name="Band A & Band B & Guest",
                         leadArtist="Band A & Band B & Guest",
                         sourcePage=rex.AGENDA)
        before = {"schema": publisher.SCHEMA, "approvals": []}
        calls = []
        def fetch(url, cache):
            calls.append(url)
            return {URL: detail(), rex.AGENDA: agenda(row())}[url]
        result, report = pipeline.build(registry, catalogue, before, today,
                                         limit=1, fetch=fetch)
        self.assertEqual(len(result["approvals"]), 1, report)
        signed = result["approvals"][0]
        self.assertEqual(calls.count(rex.AGENDA), 2)
        venues = {v["id"]: v for v in catalogue["venues"]}
        artists = {a["id"]: a for a in catalogue["artists"]}
        calls.clear()
        self.assertTrue(identity.validate(signed, venues, artists, today, fetch=fetch))
        self.assertEqual(calls, [URL, rex.AGENDA])
        for stale_listing, stale_detail in (
            (agenda(row("mar 26 janvier 2027")), detail()),
            (agenda(row()), detail("✘ BAND A (Black metal - France)")),
            (agenda(row()), detail().replace("Black Metal, Metal", "Jazz, Pop")),
        ):
            def changed(url, cache):
                return {URL: stale_detail, rex.AGENDA: stale_listing}[url]
            with self.assertRaises(ValueError):
                identity.validate(signed, venues, artists, today, fetch=changed)
            rejected, _ = pipeline.build(registry, catalogue, before, today,
                                          limit=1, fetch=changed)
            self.assertEqual(rejected, before)

if __name__ == "__main__":
    unittest.main()
