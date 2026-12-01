"""Bounded international artist exploration in the existing tour budget."""
import datetime as dt
import json
import unittest

import open_world_site_research as sites
from test_music_batch_tour_handoff import CATALOGUE, DAY, NAME, URL, REGISTRY, queue, state


def pilot_state(**changes):
    return state(possibleConcertArtistIds=[], possibleFestivalNameIds=[], **changes)


class InternationalTourPilotTests(unittest.TestCase):
    def test_pilot_only_last_cohort_and_no_publication_authority(self):
        for slot in (0, 1):
            self.assertEqual(sites.select_sources(queue("Other Act"), REGISTRY, DAY,
                                                  slot=slot, music_state=pilot_state()), [])
        out = sites.select_sources(queue("Other Act"), REGISTRY, DAY,
                                   slot=2, limit=1, music_state=pilot_state())
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0]["internationalPilot"])
        self.assertEqual(out[0]["identity"]["name"], NAME)
        self.assertIsNone(out[0]["identity"]["knownArtistId"])
        self.assertFalse(out[0]["claimedOfficial"])
        self.assertTrue(out[0]["identity"]["researchOnly"])

    def test_pilot_preserves_venue_and_sole_existing_artist_slots(self):
        known = "https://known.example.org/"
        candidate = {"date": "2027-01-03", "source": "agenda_officiel_example",
                     "sourceUrl": "https://venue.example.org/event",
                     "officialArtistNames": ["Other Act"], "publicationAllowed": False,
                     "reviewRequired": True, "artistWebsiteHints": [
                         {"name": "Other Act", "url": known}]}
        registry = {**REGISTRY, "items": {"one": {"status": "pending_review",
                                                   "candidate": candidate}}}
        selected = sites.select_sources(queue("Other Act"), registry, DAY,
                                        slot=2, limit=1, music_state=pilot_state())
        self.assertEqual([x["url"] for x in selected], [known])
        selected = sites.select_sources(queue("Other Act"), registry, DAY,
                                        slot=2, limit=2, music_state=pilot_state())
        self.assertEqual({x["url"] for x in selected}, {known, URL})
        self.assertEqual(sum(bool(x.get("internationalPilot")) for x in selected), 1)

    def test_full_mixed_budget_never_displaces_a_venue(self):
        report = queue("Other Act")
        report["artistResearch"].extend(queue("Third Act")["artistResearch"])
        report["venueResearch"] = [{
            "name": "Example Venue", "city": "Nantes",
            "key": "venue:example-venue:nantes", "researchOnly": True}]
        candidate = {
            "date": "2027-01-03", "source": "agenda_officiel_example",
            "sourceUrl": "https://venue.example.org/event",
            "venue": "Example Venue", "city": "Nantes",
            "officialArtistNames": ["Other Act", "Third Act"],
            "publicationAllowed": False, "reviewRequired": True,
            "artistWebsiteHints": [
                {"name": "Other Act", "url": "https://other.example.org/"},
                {"name": "Third Act", "url": "https://third.example.org/"}]}
        registry = {**REGISTRY, "items": {"one": {"status": "pending_review",
                                                   "candidate": candidate}}}
        for limit in (2, 3):
            with self.subTest(limit=limit):
                baseline = sites.select_sources(report, registry, DAY,
                                                slot=2, limit=limit)
                selected = sites.select_sources(report, registry, DAY,
                                                slot=2, limit=limit,
                                                music_state=pilot_state())
                self.assertEqual(len(baseline), limit)
                self.assertEqual(len(selected), limit)
                self.assertEqual([x for x in baseline if x["kind"] == "venue"],
                                 [x for x in selected if x["kind"] == "venue"])
                self.assertEqual(sum(bool(x.get("internationalPilot"))
                                     for x in selected), limit - 2)
                self.assertTrue(any(x["kind"] == "artist"
                                    and not x.get("internationalPilot")
                                    for x in selected))

    def test_pilot_rejects_local_matched_stale_and_conflicting_hosts(self):
        for report in (
                state(possibleConcertArtistIds=["existing"], possibleFestivalNameIds=[]),
                state(possibleConcertArtistIds=[], possibleFestivalNameIds=["festival"]),
                pilot_state(identityReviewRequired=True),
                pilot_state(lastObserved="2026-09-01"),
                pilot_state(websiteHints=[URL, "https://another.example.org/"]),
                pilot_state(websiteHints=["https://www.facebook.com/example"]),
                {"research": {"wikidataCandidates": []}}):
            with self.subTest(report=report):
                self.assertEqual(sites.select_sources(queue("Other Act"), REGISTRY, DAY,
                                                       slot=2, music_state=report), [])
        report = pilot_state()
        report["research"]["wikidataCandidates"]["Q456"] = dict(
            report["research"]["wikidataCandidates"]["Q123"],
            qid="Q456", labels=["Different Act"])
        self.assertEqual(sites.select_sources(queue("Other Act"), REGISTRY, DAY,
                                               slot=2, music_state=report), [])

    def test_pilot_metrics_count_distinct_private_leads_not_publications(self):
        event = {"@type": "MusicEvent", "name": NAME,
                 "startDate": "2027-01-03T20:00:00+01:00",
                 "performer": {"@type": "MusicGroup", "name": NAME},
                 "location": {"@type": "Place", "name": "La Salle",
                              "address": {"addressCountry": "FR",
                                          "addressLocality": "Nantes"}}}
        script = '<script type="application/ld+json">' + json.dumps(event) + '</script>'
        report = sites.scan(CATALOGUE, REGISTRY, queue("Other Act"), DAY,
                            slot=2, max_sites=1, max_details=1,
                            fetch=lambda url, cache: script + script,
                            music_state=pilot_state())
        self.assertEqual(report["internationalPilotSitesConsidered"], 1)
        self.assertEqual(report["internationalPilotCandidateCount"], 1)
        self.assertEqual(len(report["candidates"]), 1)
        self.assertFalse(report["publicationAllowed"])
        self.assertFalse(report["automaticPublication"])
        self.assertTrue(report["candidates"][0]["reviewRequired"])
        self.assertFalse(report["candidates"][0]["publicationAllowed"])
        def unavailable(url, cache):
            raise OSError("synthetic unavailable")
        held = sites.scan(CATALOGUE, REGISTRY, queue("Other Act"), DAY,
                          slot=2, max_sites=1, max_details=1,
                          fetch=unavailable, music_state=pilot_state())
        self.assertEqual(held["internationalPilotSitesConsidered"], 1)
        self.assertEqual(held["internationalPilotCandidateCount"], 0)
        self.assertEqual(held["sourceChecks"]["pagesHeld"], 1)

    def test_pilot_rotates_distinct_entities(self):
        report = pilot_state()
        report["research"]["wikidataCandidates"]["Q456"] = dict(
            report["research"]["wikidataCandidates"]["Q123"],
            qid="Q456", labels=["Different Act"], websiteHints=["https://different.example.org/"])
        selected = [sites.select_sources(queue("Other Act"), REGISTRY,
                     DAY + dt.timedelta(days=i), slot=2, limit=1,
                     music_state=report)[0] for i in range(2)]
        self.assertEqual({x["identity"]["wikidataQidHint"] for x in selected}, {"Q123", "Q456"})


if __name__ == "__main__":
    unittest.main()
