import unittest

from scripts.grossesondes_linked_edition_detail import qualify_linked_edition

SITE = "https://organizer.example.org/"
PARENT = {"name": "Northern Festival 2026", "officialSite": SITE}
TITLE = "Northern Festival - vendredi 22 + samedi 23 octobre 2027"
LEAD = {"source_url": SITE, "detail_url": SITE + "events/autumn/",
        "title_hint": TITLE, "start_date_hint": "2027-10-22",
        "end_date_hint": "2027-10-23", "review_only": True,
        "publication_authorized": False}
DAY = "2026-12-16"
PAGE = ("<main><h1>" + TITLE + "</h1>"
        "<p>Vendredi 22 octobre 2027 au samedi 23 octobre 2027</p>"
        "<p>Concerts / Festivals</p><p>Le festival revient pour deux jours de punk rock.</p>"
        "<h3>Vendredi 22 octobre 2027</h3><p>Some band description.</p>"
        "<h3>Samedi 23 octobre 2027</h3></main>")


class LinkedEditionDetailTests(unittest.TestCase):
    def read(self, html=PAGE, lead=LEAD):
        return qualify_linked_edition(html, lead, PARENT, DAY,
                                     lambda url: url.startswith("https://"))

    def test_exact_page_qualifies_without_authorizing_publication(self):
        got = self.read()
        self.assertIsNotNone(got)
        self.assertTrue(got["detail_verified"])
        self.assertEqual(got["qualification"], "EXACT_LINKED_EDITION_DETAIL")
        self.assertFalse(got["publication_authorized"])
        self.assertTrue(got["review_only"])

    def test_numeric_date_range(self):
        self.assertIsNotNone(self.read(PAGE.replace(
            "Vendredi 22 octobre 2027 au samedi 23 octobre 2027",
            "22/10/2027 au 23/10/2027")))

    def test_wrong_date_or_weekday_or_conflicting_period(self):
        for html in (
            PAGE.replace("Vendredi 22 octobre 2027 au samedi 23 octobre 2027",
                         "Vendredi 29 octobre 2027 au samedi 30 octobre 2027"),
            PAGE.replace("Vendredi 22 octobre 2027 au samedi 23 octobre 2027",
                         "Jeudi 22 octobre 2027 au samedi 23 octobre 2027"),
            PAGE + "<p>19/02/2027 au 20/02/2027</p>",
        ):
            self.assertIsNone(self.read(html))

    def test_wrong_heading_and_hidden_date(self):
        self.assertIsNone(self.read(PAGE.replace(TITLE, "Other Festival 2027")))
        self.assertIsNone(self.read(PAGE.replace(
            "<p>Vendredi 22 octobre", "<p hidden>Vendredi 22 octobre")))

    def test_forged_destination_and_auxiliary_event(self):
        self.assertIsNone(self.read(lead=dict(LEAD, detail_url="https://other.example.org/event")))
        self.assertIsNone(self.read(lead=dict(LEAD, publication_authorized=True)))
        self.assertIsNone(self.read(PAGE.replace(TITLE, TITLE + " Warm-up"),
                                    dict(LEAD, title_hint=TITLE + " Warm-up")))

    def test_wrong_genre_and_cancelled(self):
        self.assertIsNone(self.read(PAGE.replace("punk rock", "cuisine")))
        self.assertIsNone(self.read(PAGE + "<p>Northern Festival 2027 annulé.</p>"))

    def test_matching_jsonld_conflict_vetoes(self):
        self.assertIsNone(self.read(PAGE + '<script type="application/ld+json">'
            '{"@type":"MusicFestival","name":"Northern Festival 2027",'
            '"startDate":"2027-10-29","endDate":"2027-10-30"}'
            '</script>'))


if __name__ == "__main__":
    unittest.main()
