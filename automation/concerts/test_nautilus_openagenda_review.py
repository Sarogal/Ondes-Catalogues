"""Reduced fixtures based on the observed Nautilus agenda card structure."""
import datetime as dt
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nautilus_openagenda_review as p

TODAY = dt.date(2026, 12, 23)
SOURCE = dict(p.PROFILE, priority="P1")


def card(uid="3471767", slug="brunch-musical-labofest-metal",
         title="Brunch Musical Labofest Métal", date="Dimanche 10 janvier 2027, 11h00",
         bill="Elgun Stone (Perpignan)", context="abc", kind="CONCERT",
         place="Le Nautilus, Perpignan"):
    return (f'<article class="oa-event oa-list-item nautilus-event-item" id="event-{uid}">'
            f'<a class="oa-event-wrapper" href="{p.AGENDA}{slug}?context={context}">'
            '<div class="oa-event-details"><p class="oa-event-range"><strong>'
            f'{date}</strong></p><h2 class="oa-event-title">{title}</h2>'
            f'<p class="oa-event-description"><span class="nautilus-event-meta">{kind}</span>{bill}</p>'
            f'<p class="oa-event-location-label">{place}</p></div></a>'
            '<div class="nautilus-agenda-ticket"><a class="nautilus-book-button" '
            'href="https://le-nautilus.org/produit/labofest-091226-metal/">BILLETTERIE</a></div></article>')


def index(*cards, heading="JANVIER 2027"):
    return ('<div class="oa-event-list nautilus-oa-events nautilus-agenda" data-container-id="oa-events">'
            f'<h2 class="nautilus-agenda-month">{heading}</h2>' + "".join(cards) + '</div>')


def january():
    return index(
        card("91547624", "labofest-metal", "Labofest Métal", "Vendredi 8 janvier 2027, 19h00",
             "Daweed O.G (Montpellier) + Banquise (Lyon)"),
        card("76675203", "labofest-metal-7215247", "Labofest Métal", "Samedi 9 janvier 2027, 19h00",
             "Cilvil War ( Perpignan) + South Side Fury ( Perpignan)"),
        card(),
        card("95867768", "concert-punk-4955913", "Concert Punk", "Vendredi 15 janvier 2027, 19h00",
             "La Cartouche (Punk - Berre l'étang) + La Reskape ( Rock Alter - Perpi.) + Les 6phonés (Punk - Perpi.)"),
    )


class NautilusReviewTests(unittest.TestCase):
    def read(self, body, source=SOURCE, url=p.AGENDA, today=TODAY):
        return p.index_candidates(body, url, source, today)

    def test_january_bills_and_distinct_sessions(self):
        rows = self.read(january())
        self.assertEqual(len(rows), 4)
        self.assertEqual(len({r["candidateId"] for r in rows}), 4)
        self.assertEqual(len({r["sourceUrl"] for r in rows}), 4)
        self.assertEqual([r["date"] for r in rows], [
            "2027-01-08", "2027-01-09", "2027-01-10", "2027-01-15"])
        self.assertEqual(rows[2]["visibleBillNames"], ["Elgun Stone"])
        self.assertEqual(rows[3]["visibleBillNames"], ["La Cartouche", "La Reskape", "Les 6phonés"])
        self.assertEqual(rows[3]["observedArtistAnnotations"][0], "Punk - Berre l'étang")
        for r in rows:
            self.assertFalse(r["publicationAllowed"])
            self.assertTrue(r["reviewRequired"])
            self.assertTrue(r["genreToConfirm"])
            self.assertTrue(r["coordinatesToVerify"])
            self.assertFalse(r["officialDetailFound"])
            self.assertEqual(r["classification"], ["punk" if r["date"] == "2027-01-15" else "metal"])
            self.assertIsNone(r["localTime"])

    def test_only_explicit_event_heading_prioritizes_genre_review(self):
        import triage
        rows = self.read(january())
        self.assertTrue(all(triage.triage(r)["reviewBucket"] == "genre_tag_review" for r in rows))
        unknown = self.read(index(card(title="Concert Alpha", bill="Alpha (Punk - France)")))[0]
        self.assertEqual(unknown["classification"], [])
        self.assertEqual(triage.triage(unknown)["reviewBucket"], "genre_unknown")
        # A known support act remains visible to the duplicate triage.
        catalogue = {"artists": [{"id": "support", "name": "La Reskape"}],
                     "venues": [{"id": "v", "name": "Le Nautilus", "city": "Perpignan"}],
                     "events": [{"id": "existing", "date": "2027-01-15", "venueId": "v",
                                 "artistIds": ["support"], "title": "Another title"}]}
        self.assertEqual(triage.triage(rows[-1], catalogue)["reviewBucket"], "possible_duplicate")

    def test_context_is_not_identity(self):
        self.assertEqual(self.read(index(card(context="a"))), self.read(index(card(context="b"))))
        self.assertEqual(len(self.read(index(card(context="a"), card(context="b")))), 1)

    def test_conflicting_ids_and_urls_are_held(self):
        self.assertEqual(self.read(index(card(), card(bill="Other (France)"))), [])
        self.assertEqual(self.read(index(card(), card(uid="999"))), [])
        self.assertEqual(self.read(index(card(), card(title="Concert annulé"))), [])

    def test_reject_ambiguous_dates_and_bills(self):
        for c in (card(date="Lundi 10 janvier 2027, 11h00"),
                  card(date="Dimanche 10 janvier 2027, 25h00"),
                  card(date="10 au 12 janvier 2027"),
                  card(date="Dimanche 10 février 2027, 11h00"),
                  card(bill="Elgun Stone (Perpignan) + Inconnu (France"),
                  card(bill="Un spectacle superbe à ne pas manquer"),
                  card(kind="ATELIER"), card(place="Other, Perpignan"),
                  card(title="Concert reporté")):
            with self.subTest(card=c):
                self.assertEqual(self.read(index(c)), [])
        self.assertEqual(self.read(index(card()), today=dt.date(2027, 1, 11)), [])

    def test_explicit_month_header_can_supply_year(self):
        self.assertEqual(self.read(index(card(date="Dimanche 10 janvier, 11h00")))[0]["date"], "2027-01-10")
        self.assertEqual(self.read(index(card(date="Dimanche 10 janvier, 11h00"), heading="JANVIER")), [])

    def test_scope_and_non_first_party_links(self):
        self.assertEqual(self.read(index(card()), source=dict(SOURCE, publish_automatically=True)), [])
        self.assertEqual(self.read(index(card()), url="https://other.example/"), [])
        self.assertEqual(self.read(index(card()).replace("le-nautilus.org/agenda/", "other.example/agenda/")), [])
        self.assertEqual(self.read(index(card()).replace("?context=", "?unreviewed=")), [])

    def test_registered_source_and_scan_uses_only_existing_guarded_index(self):
        import discover
        path = Path(__file__).with_name("sources.json")
        source = next(s for s in json.loads(path.read_text())["venues"] if s["id"] == p.SOURCE_ID)
        self.assertTrue(p.source_matches(source))
        report = []
        with patch.object(discover, "robots_allow", return_value=True) as robots, \
             patch.object(discover, "download", return_value=(january(), p.AGENDA)) as download:
            rows = discover.scan_venues({"venues": [source]}, set(), TODAY, report)
        self.assertEqual(len(rows), 4)
        self.assertEqual(download.call_count, 1)
        self.assertEqual(robots.call_count, 1)
        self.assertEqual(report[0]["candidatesDetected"], 4)
        self.assertEqual(report[0]["eventDetailPagesFetched"], 0)
        self.assertTrue(all(r["reviewRequired"] and not r["publicationAllowed"] for r in rows))
        with patch.object(discover, "robots_allow", return_value=False), \
             patch.object(discover, "download") as download:
            self.assertEqual(discover.scan_venues({"venues": [source]}, set(), TODAY, []), [])
            download.assert_not_called()


if __name__ == "__main__":
    unittest.main()
