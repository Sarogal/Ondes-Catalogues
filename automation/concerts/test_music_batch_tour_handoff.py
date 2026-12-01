"""Private batch-to-tour navigation: no live network or source admission."""
import datetime as dt
import json
import unittest

import open_world_site_research as sites
import open_world_frontier as frontier
import wikidata_music_cycle as cycle

DAY = dt.date(2026, 12, 1)
NAME = "Example Metal Act"
URL = "https://artist.example.org/"
CATALOGUE = {"schemaVersion": 1, "artists": [], "venues": [], "events": []}
REGISTRY = {"schema": "grossesondes.concert.intake.v1", "items": {}}


def state(**changes):
    value = cycle.new_state()
    row = {
        "qid": "Q123", "labels": [NAME], "websiteHints": [URL],
        "musicbrainzIdHints": [], "lastObserved": DAY.isoformat(),
        **{flag: False for flag in (
            "publicationAllowed", "identityAuthenticated", "genreAuthenticated",
            "officialWebsiteAuthenticated", "concertVerified", "identifierConflict",
            "externalNameAmbiguous", "localNameAmbiguous", "identityReviewRequired")},
        **changes,
    }
    value["research"] = {"schema": cycle.RESEARCH_SCHEMA, "publicationAllowed": False,
                         "approvalsProposed": 0, "wikidataCandidates": {"Q123": row}}
    return value


def queue(name=NAME, **changes):
    return {"schema": frontier.SCHEMA, "publicationAllowed": False,
            "venueResearch": [], "artistResearch": [{
                "name": name, "key": frontier.identity("artist", name),
                "researchOnly": True, **changes}]}


class BatchTourHandoffTests(unittest.TestCase):
    def test_exact_fresh_batch_website_is_an_untrusted_tour_seed(self):
        chosen = sites.select_sources(queue(), REGISTRY, DAY, music_state=state())
        self.assertEqual(len(chosen), 1)
        self.assertEqual(chosen[0]["url"], URL)
        self.assertTrue(chosen[0]["batchWikidataHint"])
        self.assertFalse(chosen[0]["claimedOfficial"])
        calls = []
        def fetch(url, cache):
            calls.append(url)
            return "<html><title>Example Metal Act</title></html>"
        report = sites.scan(CATALOGUE, REGISTRY, queue(), DAY,
                            max_sites=1, max_details=1, fetch=fetch, music_state=state())
        self.assertEqual(calls, [URL])
        self.assertEqual(report["batchWikidataSitesConsidered"], 1)
        self.assertFalse(report["publicationAllowed"])
        self.assertFalse(report["automaticPublication"])
        self.assertEqual(report["candidates"], [])

    def test_stale_ambiguous_multiple_and_unrelated_hints_are_held(self):
        for report in (
                state(identityReviewRequired=True), state(lastObserved="2026-09-01"),
                state(websiteHints=[URL, "https://other.example.org/"]),
                state(websiteHints=["https://www.facebook.com/example"]),
                state(websiteHints=["http://artist.example.org/"]),
                state(labels=["Unrelated"]), None):
            with self.subTest(report=report):
                self.assertEqual(sites.select_sources(queue(), REGISTRY, DAY,
                                                       music_state=report), [])
        self.assertEqual(sites.select_sources(queue(ambiguousKnownIdentity=True),
                                               REGISTRY, DAY, music_state=state()), [])

    def test_batch_does_not_displace_existing_performer_link(self):
        known = "https://known.example.org/"
        candidate = {"date": "2027-01-03", "source": "agenda_officiel_example",
                     "sourceUrl": "https://venue.example.org/event",
                     "officialArtistNames": [NAME], "publicationAllowed": False,
                     "reviewRequired": True, "artistWebsiteHints": [
                         {"name": NAME, "url": known}]}
        registry = {**REGISTRY, "items": {"one": {"status": "pending_review",
                                                   "candidate": candidate}}}
        selected = sites.select_sources(queue(), registry, DAY, music_state=state())
        self.assertEqual([x["url"] for x in selected], [known])
        self.assertFalse(selected[0].get("batchWikidataHint", False))

    def test_tour_event_from_batch_remains_quarantined(self):
        seed = sites.select_sources(queue(), REGISTRY, DAY, music_state=state())[0]
        event = {"@type": "MusicEvent", "name": NAME, "startDate": "2027-01-03T20:00:00+01:00",
                 "performer": {"@type": "MusicGroup", "name": NAME},
                 "location": {"@type": "Place", "name": "La Salle",
                              "address": {"addressCountry": "FR",
                                          "addressLocality": "Nantes"}}}
        rows = sites.artist_leads('<script type="application/ld+json">' + json.dumps(event)
                                  + '</script>', URL, seed, CATALOGUE, DAY)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["source"], "open_world_artist_tour_research")
        self.assertFalse(rows[0]["sourceAuthorityVerified"])
        self.assertTrue(rows[0]["openWorldSourceUnverified"])
        self.assertFalse(rows[0]["publicationAllowed"])
        self.assertTrue(rows[0]["reviewRequired"])


if __name__ == "__main__":
    unittest.main()
