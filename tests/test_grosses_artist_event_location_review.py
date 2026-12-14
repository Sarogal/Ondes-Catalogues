import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "festival-automation")]
from grossesondes_artist_event_location_review import artist_event_location_review

SITE = "https://festival-exemple.fr/"
ARTIST = "https://groupe-exemple.fr/"
EVENT = ARTIST + "event-details/festival-exemple"
TICKET = SITE + "billetterie-2027"
ROW = {"name": "Festival Exemple 2027", "officialSite": SITE,
       "startDate": "2027-09-11", "endDate": "2027-09-11"}
HTML = ('<main><h1 data-hook="event-title">FESTIVAL EXEMPLE</h1>'
        '<p>sam. 11 sept.</p><p>Quartier du Centre</p>'
        '<a href="' + TICKET + '">Acheter des billets</a>'
        '<h2>Heure et lieu</h2><p>11 sept. 2027, 19:30</p>'
        '<p>Quartier du Centre, All. du 19 mars 1962, 48230 Chanac, France</p>'
        '<h2>À propos de l’événement</h2><p><a href="' + TICKET + '">' +
        TICKET + '</a></p></main>')


class ArtistEventLocationReviewTests(unittest.TestCase):
    def review(self, html=HTML, row=ROW, event=EVENT, links=(TICKET,), artist=ARTIST):
        return artist_event_location_review(row, artist, event, html, links, "2026-12-14")

    def test_exact_artist_page_is_research_only(self):
        result = self.review()
        self.assertIsNotNone(result)
        self.assertEqual(result["city"], "Chanac")
        self.assertEqual(result["postalCodeHint"], "48230")
        self.assertEqual(result["eventDate"], "2027-09-11")
        self.assertEqual(result["organizerLink"], TICKET)
        self.assertFalse(result["artistIdentityAuthenticated"])
        self.assertFalse(result["eventLocationConfirmed"])
        self.assertFalse(result["publicationAuthorized"])
        for field in ("lat", "lon", "venue", "startTime", "lineup"):
            self.assertNotIn(field, result)

    def test_reject_wrong_edition_and_ambiguous_details(self):
        for html in (
            HTML.replace("FESTIVAL EXEMPLE", "AUTRE FESTIVAL"),
            HTML.replace("11 sept. 2027", "12 sept. 2027"),
            HTML.replace("11 sept. 2027", "11 sept. 2026"),
            HTML.replace("11 sept. 2027", "11 sept."),
            HTML.replace("19:30", "29:30"),
            HTML.replace("48230 Chanac, France", "48230 Chanac, Belgique"),
            HTML.replace("Quartier du Centre, All.", "Parking, All."),
            HTML.replace("<h2>Heure et lieu</h2>", "<h2>Adresse organisateur</h2>"),
            HTML.replace("<p>11 sept.", "<p hidden>11 sept."),
            HTML.replace("<h2>À propos", "<p>Autre adresse</p><h2>À propos"),
            HTML.replace("</main>", "<p>Festival annulé</p></main>"),
            HTML.replace("</main>", "<h1>Autre événement</h1></main>"),
            HTML.replace("<main>", "<footer>").replace("</main>", "</footer>"),
            HTML.replace("Acheter des billets", "Accueil"),
            HTML.replace("</main>", '<a href="https://other.fr/tickets">Tickets</a></main>'),
            HTML.replace(TICKET, TICKET + "?redirect=x"),
        ):
            with self.subTest(html=html):
                self.assertIsNone(self.review(html))
        for row in (dict(ROW, endDate="2027-09-12"), dict(ROW, cancelled=True),
                    dict(ROW, status="Reporté"), dict(ROW, department="75"),
                    dict(ROW, city="Paris"), dict(ROW, name="Festival Exemple 2026")):
            self.assertIsNone(self.review(row=row))

    def test_source_links_must_be_scoped_and_independently_supplied(self):
        for links in ((), (SITE,), (SITE + "other",), ("https://other.fr/",)):
            self.assertIsNone(self.review(links=links))
        for event in (ARTIST, "https://other.fr/event-details/festival-exemple",
                      EVENT + "?x=1", EVENT + "#detail"):
            self.assertIsNone(self.review(event=event))
        self.assertIsNone(self.review(artist=SITE, event=SITE + "event-details/festival"))
        self.assertIsNone(self.review(HTML.replace(
            '<a href="' + TICKET + '">Acheter des billets</a>',
            '<footer><a href="' + TICKET + '">Acheter des billets</a></footer>')))
