"""No-network tests for exact venue-event performer link observations."""
import copy
import datetime as dt
import json
import unittest

import artist_venue_link_research as research

DAY = dt.date(2026, 11, 30)
URL = "https://venue.example.org/concert"
ARTIST = "https://artist.example.org/"
VENUE = {"id": "room", "name": "La Salle", "city": "Nantes"}
LEAD = {"sourceUrl": URL, "date": "2027-01-03", "venue": "La Salle",
        "city": "Nantes", "leadArtist": "New Act", "reviewBucket": "genre_unknown",
        "publicationAllowed": False}
EVENT = {"@type": "MusicEvent", "url": URL, "startDate": "2027-01-03T20:00:00+01:00",
         "location": {"@type": "Place", "name": "La Salle",
                      "address": {"addressLocality": "Nantes", "addressCountry": "FR"}},
         "performer": {"@type": "MusicGroup", "name": "New Act", "url": ARTIST}}


def html(event):
    return '<script type="application/ld+json">' + json.dumps(event) + '</script>'


def registry(*leads):
    return {"schema": research.intake.REGISTRY_SCHEMA, "items": {
        str(i): {"status": "pending_review", "candidate": lead}
        for i, lead in enumerate(leads)}}


class VenueArtistLinkResearchTests(unittest.TestCase):
    def test_exact_fresh_link_never_authenticates_or_approves(self):
        result = research.build(registry(LEAD), {"schemaVersion": 1, "venues": [VENUE]},
                                DAY, fetch=lambda u, c: html(EVENT),
                                origin=lambda v, u: URL)
        self.assertEqual(result["eventPagesChecked"], 1)
        self.assertEqual(result["linkObservations"], 1)
        fact = result["facts"][0]
        self.assertEqual(fact["artistUrl"], ARTIST)
        self.assertFalse(fact["officialDomainVerified"])
        self.assertFalse(result["publicationAllowed"])
        self.assertEqual(result["officialDomainsAuthenticated"], 0)
        self.assertEqual(result["approvalsProposed"], 0)

    def test_date_location_bill_and_unrelated_event_never_transfer_links(self):
        for changed in (
            dict(EVENT, startDate="2027-01-04"),
            dict(EVENT, eventStatus="https://schema.org/EventCancelled"),
            dict(EVENT, url=URL + "/other"),
            dict(EVENT, location=dict(EVENT["location"], name="Other venue")),
            dict(EVENT, performer=dict(EVENT["performer"], name="New Act Tribute")),
            dict(EVENT, performer=dict(EVENT["performer"], url="https://venue.example.org/artist")),
            dict(EVENT, performer={"@type": "MusicGroup", "name": "New Act",
                                   "sameAs": ARTIST}),
            [EVENT, {"@type": "Event", "name": "Other event"}],
        ):
            self.assertEqual(research.links(LEAD, VENUE, html(changed)), [])

    def test_unregistered_or_conflicting_event_urls_are_never_fetched(self):
        catalogue = {"schemaVersion": 1, "venues": [VENUE]}
        for reg, origin in (
            (registry(LEAD), lambda v, u: None),
            (registry(LEAD, dict(LEAD, date="2027-01-04")), lambda v, u: URL),
            (registry(dict(LEAD, date="2000-01-01")), lambda v, u: URL),
        ):
            result = research.build(reg, catalogue, DAY, origin=origin,
                                    fetch=lambda *a: self.fail("unexpected fetch"))
            self.assertEqual(result["eventPagesChecked"], 0)
            self.assertEqual(result["linkObservations"], 0)


if __name__ == "__main__":
    unittest.main()
