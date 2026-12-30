import datetime as dt
import unittest
from unittest.mock import patch

import organizer_visible_itinerary as itinerary
import open_world_frontier as frontier
import intake_archive
import triage

DAY = dt.date(2026, 12, 29)
BASE = "https://arvranfest.fr/nos-evenements/"
TICKETS = "https://www.helloasso.com/associations/ar-vran-productions"
SOURCE = {"id": "official-20261229-ar-vran-productions-itinerary",
          "name": "Ar' Vran Productions", "url": BASE, "priority": "P2",
          "adapter": itinerary.PROFILE, "ticketAssociationUrl": TICKETS,
          "city": "Janzé", "department": "35", "publish_automatically": False}
HINTS = [
    {"name": "Le Salem Bar", "city": "Le Haillan", "department": "33"},
    {"name": "Secret Place", "city": "Saint-Jean-de-Védas", "department": "34"},
    {"name": "Le Klub", "city": "Paris", "department": "75"},
]
LINKS = [TICKETS + "/evenements/release-party-gwydion-avec-aktarum-razkhaal" + suffix
         for suffix in ("", "-secret-place", "-le-klub")]
# Minimal reconstruction of the relevant visible headings and factual fields;
# not an assertion that the full live DOM has already been fetched by the engine.
HTML = """<main><h2>Nos événements</h2><p>Le festival et ses événements.</p>
<h2>Release party Gwydion - Aktarum - Razkhaal</h2>
<p>GWYDION (Epic Folk metal – Portugal), AKTARUM (Troll Metal – Belgique)
et RAZKHAAL (Black Folk Metal – Belgique).</p>
<p>– 04/02/27 : Le Salem Bar (33)<br>– 05/02/27 : Le Secret Place (34)<br>
– 06/02/27 : Le Klub (75)</p>""" + "".join(
    f'<h5>{d} février 2027</h5><p><a href="{u}">Réserver</a></p>'
    for d, u in zip(("Jeudi 4", "Vendredi 5", "Samedi 6"), LINKS)
) + "</main>"


class OrganizerVisibleItineraryTests(unittest.TestCase):
    def scan(self, html=HTML, source=SOURCE, hints=HINTS, actual=BASE):
        return itinerary.scan(html, actual, source, DAY, hints)

    def test_three_official_stops_private_and_all_names(self):
        rows = self.scan()
        self.assertEqual([r["date"] for r in rows], ["2027-02-04", "2027-02-05", "2027-02-06"])
        self.assertEqual([r["city"] for r in rows], ["Le Haillan", "Saint-Jean-de-Védas", "Paris"])
        self.assertEqual([r["ticketUrl"] for r in rows], LINKS)
        for row in rows:
            self.assertEqual(frontier.observed_artists(row), ["Gwydion", "Aktarum", "Razkhaal"])
            self.assertEqual(row["classification"], ["Epic Folk metal", "Troll Metal", "Black Folk Metal"])
            self.assertTrue(row["venueCityHintOnly"])
            self.assertFalse(row["publicationAllowed"])
            self.assertFalse(row["officialDetailFound"])
            self.assertNotIn("eventDetailUrl", row)
            self.assertNotIn("officialArtistNames", row)
        classified, _, counts = triage.classify(rows, {"events": [], "artists": [], "venues": []})
        reg, _ = intake_archive.merge(None, {"schema": intake_archive.DISCOVERY_SCHEMA,
            "candidates": classified, "triageCounts": counts}, "2026-12-29T10:00:00Z")
        self.assertEqual(len(reg["items"]), 3)

    def test_other_organizer_same_reader(self):
        source = dict(SOURCE, id="other-organizer", name="Another organizer",
                      url="https://example.org/concerts/",
                      ticketAssociationUrl="https://www.helloasso.com/associations/another-organizer")
        html = HTML.replace(TICKETS, source["ticketAssociationUrl"]).replace("Gwydion", "Band Alpha")
        rows = self.scan(html, source, actual=source["url"])
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1]["leadArtist"], "Band Alpha")

    def test_never_infer_organizer_city_or_choose_ambiguous_venue(self):
        self.assertTrue(all(r["city"] is None for r in self.scan(hints=[])))
        rows = self.scan(hints=HINTS + [{"name": "Secret Place", "department": "34", "city": "Other city"}])
        self.assertIsNone(rows[1]["city"])

    def test_link_must_belong_to_same_date_and_association(self):
        self.assertEqual(len(self.scan(HTML.replace(LINKS[1], LINKS[1].replace("ar-vran-productions", "some-other-org")))), 2)
        self.assertEqual(len(self.scan(HTML.replace("Vendredi 5", "Jeudi 5"))), 2)
        self.assertEqual(len(self.scan(HTML.replace(LINKS[1], LINKS[0]))), 1)
        self.assertEqual(len(self.scan(HTML.replace(LINKS[1], LINKS[1] + "?checkout=1"))), 2)

    def test_no_hidden_or_canceled_or_unrelated_rows(self):
        self.assertEqual(self.scan(HTML.replace("<main>", "<main hidden>")), [])
        self.assertEqual(self.scan(HTML.replace("GWYDION (", "Annulé : GWYDION (")), [])
        self.assertEqual(self.scan(HTML.replace("Release party Gwydion", "Festival Gwydion")), [])
        self.assertEqual(len(self.scan(HTML.replace("– 05/02/27 : Le Secret Place (34)", "– 05/02/27 : Le Secret Place (34) – 05/02/27 : Another Venue (34)"))), 2)
        self.assertEqual(len(self.scan(HTML.replace("05/02/27", "05/02/26"))), 2)

    def test_reject_redirect_or_unreviewed_mode(self):
        with self.assertRaises(ValueError):
            self.scan(actual=BASE + "changed/")
        with self.assertRaises(ValueError):
            self.scan(source=dict(SOURCE, publish_automatically=True))

    def test_stability_tracks_ticket_and_bill(self):
        row = self.scan()[1]
        for patch_fields in ({"ticketUrl": LINKS[0]}, {"artistNamesToVerify": ["Gwydion"]}):
            self.assertNotEqual(intake_archive.identity_signature(row),
                intake_archive.identity_signature(dict(row, **patch_fields)))

    def test_existing_p2_scan_reads_only_organizer_page_and_does_not_duplicate_by_listing(self):
        import discover
        report = []
        with patch.object(discover, "download", return_value=(HTML, BASE)) as fetch, patch.object(discover, "robots_allow", return_value=True):
            rows = discover.scan_venues({"venues": [SOURCE]}, {("officialUrl", BASE)}, DAY, report,
                                       venue_identity_hints=HINTS)
        self.assertEqual([call.args[0] for call in fetch.call_args_list], [BASE])
        self.assertEqual(len(rows), 3)
        self.assertFalse(any(r["possibleExistingConcert"] for r in rows))
        self.assertEqual(report[0]["eventDetailPagesFetched"], 0)

if __name__ == "__main__":
    unittest.main()
