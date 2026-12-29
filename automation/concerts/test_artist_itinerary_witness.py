"""Reconstructed visible fields of the 4–6 Feb 2027 tour, no live requests."""
import datetime as dt
import unittest

import artist_itinerary_witness as witness
import organizer_visible_itinerary as itinerary
import source_cross_domain_corroboration as cross
import source_cross_domain_live_recheck as live
import source_evidence_probe as probe
from test_organizer_visible_itinerary import HTML, BASE, SOURCE, HINTS, DAY, LINKS
from test_source_cross_domain_live_recheck import report as ordinary_report, html as ordinary_html

ARTIST_URL = "https://aktarum.com/tour-dates/"
ARTIST_HTML = '<html><head><title>Aktarum Tour Dates</title></head><body><h2>Upcoming shows</h2>' + "".join(
    f'<article><div>{d} Feb 2027</div><div>{v} – Gwydion: Album release</div>'
    f'<div>🇫🇷 {c}, France</div><a href="{u.replace("/associations/", "/beta/associations/")}">Tickets</a></article>'
    for d, v, c, u in zip((4,5,6), ("Salem Bar","Secret Place","Le Klub"),
                           ("Le Haillan","Saint-Jean-de-Védas","Paris"), LINKS)
) + '<h2>Live history</h2><p>Past shows</p></body></html>'


def private_report(indices=(0,1,2), stable=2):
    rows = itinerary.scan(HTML, BASE, SOURCE, DAY, HINTS)
    reg = {"schema": "grossesondes.concert.intake.v1", "items": {
        str(i): {"candidate": rows[i], "status": "pending_review", "stableObservations": stable}
        for i in indices}}
    return cross.build(reg, {"schemaVersion": 1, "events": []}, DAY)


class ArtistItineraryWitnessTests(unittest.TestCase):
    def test_exact_three_dates_independently_replayed(self):
        for i in range(3):
            data = private_report((i,))
            self.assertEqual(len(data["groups"]), 0)
            self.assertEqual(len(data["reviewedItineraryLeads"]), 1)
            reads = []
            def fetch(url, cache):
                reads.append(url)
                return HTML if url == BASE else ARTIST_HTML
            out = live.build(data, DAY, slot=2, fetch=fetch)
            self.assertEqual(reads, [BASE, ARTIST_URL])
            self.assertEqual(out["checks"], [])  # legacy Publisher never consumes this as individual proof
            proof, = out["itineraryChecks"]
            self.assertTrue(proof["freshOrganizerArtistItineraryMatch"])
            self.assertFalse(proof["crossDomainEventVerified"])
            self.assertFalse(proof["publisherAuthorityGranted"])
            self.assertEqual(proof["artistObservation"]["city"], HINTS[i]["city"])
            self.assertTrue(proof["artistObservation"]["sameTicketCampaignLinked"])
            self.assertFalse(proof["artistObservation"]["ticketPageFetched"])
            self.assertFalse(proof["artistObservation"]["coordinatesVerified"])

    def test_no_incorrect_independent_witness(self):
        data = private_report((1,))
        for altered in (
            ARTIST_HTML.replace("5 Feb 2027", "15 Feb 2027"),
            ARTIST_HTML.replace("Saint-Jean-de-Védas", "Montpellier"),
            ARTIST_HTML.replace("Secret Place", "Another Place"),
            ARTIST_HTML.replace("Gwydion: Album release", "Other Band: Album release"),
            ARTIST_HTML.replace("Aktarum Tour Dates", "Unrelated Tour Dates"),
            ARTIST_HTML.replace("Secret Place – Gwydion", "Secret Place – Cancelled Gwydion"),
            ARTIST_HTML.replace(LINKS[1].replace("/associations/", "/beta/associations/"), LINKS[0]),
            ARTIST_HTML.replace("Upcoming shows", "Live history"),
            ARTIST_HTML.replace("<article>", "<article hidden>"),
        ):
            with self.subTest(altered=altered[:60]):
                r = live.build(data, DAY, slot=2,
                               fetch=lambda u,c: HTML if u == BASE else altered)
                self.assertFalse(r["itineraryChecks"][0]["freshOrganizerArtistItineraryMatch"])
                self.assertFalse(r["publicationAllowed"])

    def test_two_days_required_and_no_untrusted_artist_url(self):
        self.assertEqual(private_report(stable=1)["reviewedItineraryLeads"], [])
        data = private_report((1,))
        data["reviewedItineraryLeads"][0]["artistNamesToVerify"] = ["Gwydion", "Unrelated"]
        hits = []
        out = live.build(data, DAY, slot=2, fetch=lambda u,c: hits.append(u))
        self.assertEqual(hits, [])
        self.assertEqual(out["itineraryChecks"], [])

    def test_organizer_changed_no_artist_fetch(self):
        reads = []
        result = live.build(private_report((1,)), DAY, slot=2,
                            fetch=lambda u,c: reads.append(u) or HTML.replace("05/02/27", "15/02/27"))
        self.assertEqual(reads, [BASE])
        self.assertEqual(result["itineraryChecks"][0]["state"], "organizer_itinerary_no_match")

    def test_artist_network_failure_keeps_first_party_observation(self):
        def fetch(url, cache):
            if url == BASE:
                return HTML
            raise OSError("network held")
        result = live.build(private_report((1,)), DAY, slot=2, fetch=fetch)
        r, = result["itineraryChecks"]
        self.assertIsNotNone(r["organizerObservation"])
        self.assertFalse(r["freshOrganizerArtistItineraryMatch"])
        self.assertEqual(r["failedPhase"], "artist")
        self.assertFalse(r["publicationAllowed"])

    def test_shared_group_budget_even_with_existing_groups(self):
        data = private_report()
        data["groups"] = ordinary_report()["groups"]
        hits = []
        def fetch(url, cache):
            hits.append(url)
            if url == BASE:
                return HTML
            if url == ARTIST_URL:
                return ARTIST_HTML
            return ordinary_html(url)
        seen = set()
        for i in range(3):
            hits.clear()
            out = live.build(data, DAY, slot=i, limit=1, fetch=fetch)
            self.assertLessEqual(out["totalReviewGroups"], 1)
            self.assertLessEqual(len(hits), 6)
            if out["itineraryChecks"]:
                seen.add("tour")
            if out["checks"]:
                seen.add("individual")
        self.assertIn("tour", seen)
        # Test ordinary route unchanged when the itinerary queue is absent.
        del data["reviewedItineraryLeads"]
        out = live.build(data, DAY, slot=2, limit=1, fetch=fetch)
        self.assertEqual(len(out["checks"]), 1)
        self.assertEqual(out["itineraryChecks"], [])


if __name__ == "__main__":
    unittest.main()
