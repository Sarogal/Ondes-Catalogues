"""Private observation -> selector -> fresh Publisher certificate regression."""
from copy import deepcopy
from datetime import date
import unittest
from test_curated_ticket_pair import LEAD, TODAY, TICKET, institution, FRIDAY, SATURDAY
from curated_future_lead_watch import PRIVATE_STATUS, visible_day_bill
from curated_corroboration import OPTIONAL_SOURCES, scan
from grossesondes_reviewed_ticket_edition import (
    private_proposal, validate_private_proposal, independently_verify,
    validate_verified_row, conflicts_with_catalogue,
)
from national_reviewed_ticket_preflight import proposals

TICKET_LIVE = TICKET.replace("<h1>Ragefest 2027</h1>",
    "<h1>Ragefest 2027</h1><p>Rage Tour – Espace René Cassin – La Gare</p>")
INSTITUTION_LIVE = institution().replace("Ragefest (ex-On", "Ragefest 2027 (ex-On").replace(
    "Espace René Cassin.", "Espace René Cassin – La Gare.").replace("Billetterie</a>", "Billetterie officielle Rage Tour</a>")


class ReviewedTicketEditionTests(unittest.TestCase):
    def setUp(self):
        self.row = private_proposal(LEAD["id"], TODAY)
        self.calls = []

    def fetch(self, url):
        self.calls.append(url)
        return INSTITUTION_LIVE if url == OPTIONAL_SOURCES[0]["url"] else TICKET_LIVE

    def test_fresh_pair_can_certify_map_free_row(self):
        verified = independently_verify(self.row, TODAY, self.fetch)
        self.assertEqual(self.calls, [OPTIONAL_SOURCES[0]["url"], LEAD["source_url"]])
        self.assertIsNotNone(verified)
        self.assertEqual(verified["lineup"], FRIDAY + SATURDAY)
        self.assertEqual(verified["bands"], 10)
        self.assertFalse(verified["showOnMap"])
        self.assertIsNone(verified["lat"])
        self.assertEqual(validate_verified_row(self.row, verified, TODAY), verified)
        self.assertIsNone(validate_verified_row(self.row, dict(verified, lat=46.5), TODAY))

    def test_untrusted_selector_never_fetches(self):
        for row in (dict(self.row, officialSite="https://other.invalid"),
                    dict(self.row, lineup=["Fake"]), dict(self.row, startDate="2027-03-25")):
            self.assertIsNone(independently_verify(row, TODAY, self.fetch))
        self.assertEqual(self.calls, [])

    def test_fresh_organizer_venue_genre_cancellation_and_roster_checks(self):
        for page in (
            INSTITUTION_LIVE.replace("metal et punk", "jazz"),
            INSTITUTION_LIVE.replace("Rage Tour", "Autre"),
            INSTITUTION_LIVE.replace("Espace René Cassin – La Gare", "Autre salle"),
            INSTITUTION_LIVE.replace("10 groupes", "11 groupes"),
            INSTITUTION_LIVE.replace("10 groupes", "10 groupes, événement annulé"),
        ):
            self.assertIsNone(independently_verify(self.row, TODAY,
                lambda url: page if url == OPTIONAL_SOURCES[0]["url"] else TICKET_LIVE))
        self.assertIsNone(independently_verify(self.row, TODAY,
            lambda url: INSTITUTION_LIVE if url == OPTIONAL_SOURCES[0]["url"] else TICKET_LIVE.replace("Spleen", "Other")))
        self.assertIsNone(independently_verify(self.row, TODAY,
            lambda url: INSTITUTION_LIVE if url == OPTIONAL_SOURCES[0]["url"] else TICKET_LIVE + "<p>Annulé</p>"))

    def test_identity_collision_and_past(self):
        self.assertTrue(conflicts_with_catalogue(self.row,
            [{"slug": "old-2027", "name": "On n'a plus 20 ans 2027", "startDate": "2027-03-26"}], []))
        self.assertIsNone(validate_private_proposal(self.row, "2027-03-28"))

    def test_distinct_observation_days_only_nominate_no_artists(self):
        first = {"status": PRIVATE_STATUS, "firstSeen": "2026-12-27", "lastSeen": "2026-12-27",
            "lastVisibleDigest": "a"*64, "publication_authorized": False,
            "claim": [LEAD[k] for k in ("name", "start_date", "end_date", "date_phrase", "source_url")],
            "day_bill_review_only": visible_day_bill(LEAD, TICKET)}
        state = {"schema": "grossesondes.source-watch.v1",
            "curated_future_lead_observations": {LEAD["id"]: first}}
        scan(state, [LEAD], TODAY, fetch=lambda _: INSTITUTION_LIVE, limit=1, sources=OPTIONAL_SOURCES)
        cat, history = {"schema": 1, "festivals": []}, {"schema": 2, "knownFestivals": []}
        self.assertEqual(proposals([LEAD], state, cat, history, TODAY), [self.row])
        same_day = deepcopy(state)
        same_day["curated_future_lead_observations"][LEAD["id"]]["lastSeen"] = TODAY
        self.assertEqual(proposals([LEAD], same_day, cat, history, TODAY), [])
        self.assertEqual(proposals([LEAD], state, cat, history, "2027-01-05"), [])
        self.assertEqual(proposals([LEAD], state, {"schema": 1, "festivals": [self.row]}, history, TODAY), [])


if __name__ == "__main__":
    unittest.main()
