import unittest

from scripts.grossesondes_linked_edition_leads import linked_edition_leads


SITE = "https://organizer.example.org/"
PARENT = {"slug": "northern-festival-2026", "name": "Northern Festival 2026",
          "officialSite": SITE, "startDate": "2026-10-23", "endDate": "2026-10-24"}
WINTER = {"slug": "northern-festival-2027-winter", "name": "Northern Festival 2027 Winter Edition",
          "officialSite": SITE + "events/winter/", "startDate": "2027-02-19",
          "endDate": "2027-02-20"}


def card(href="/events/autumn/", title="Northern Festival - 22 et 23 octobre 2027",
         dates="22/10/2027 au 23/10/2027"):
    return ('<a href="' + href + '"><img alt=""><div><h5>' + title
            + '</h5><p>' + dates + '</p></div><span>Concerts / Festivals</span></a>')


class LinkedEditionLeadTests(unittest.TestCase):
    def read(self, html, parent=PARENT):
        return linked_edition_leads(html, SITE, parent, [PARENT, WINTER],
                                   "2026-12-16", lambda url: url.startswith("https://"))

    def test_existing_winter_and_distinct_autumn(self):
        rows = self.read(card("/events/winter/", "Northern Festival 2027 Winter Edition",
                              "19/02/2027 au 20/02/2027") + card())
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["detail_url"], SITE + "events/autumn/")
        self.assertEqual(rows[0]["start_date_hint"], "2027-10-22")
        self.assertEqual(rows[0]["end_date_hint"], "2027-10-23")
        self.assertFalse(rows[0]["publication_authorized"])
        self.assertTrue(rows[0]["review_only"])

    def test_same_dates_different_link_are_duplicate(self):
        self.assertEqual(self.read(card(dates="19/02/2027 au 20/02/2027")), [])

    def test_external_hidden_or_unregistered_routes(self):
        for href in ("https://other.example.org/events/autumn/", "/events/../autumn/",
                     "/events/autumn/?id=123", "https://user@organizer.example.org/event"):
            self.assertEqual(self.read(card(href)), [])
        self.assertEqual(self.read("<div hidden>" + card() + "</div>"), [])
        self.assertEqual(self.read(card(), dict(PARENT, officialSite="https://other.example.org/")), [])

    def test_wrong_year_name_dates_or_cancelled(self):
        for html in (card(title="Other Festival 2027"),
                     card(title="Northern Festival 2028"),
                     card(title="Northern Festival 2027 annulé"),
                     card(dates="22/10/2026 au 23/10/2026"),
                     card(dates="31/02/2027 au 01/03/2027"),
                     card(dates="22/10/2027 au 23/10/2027 19/02/2027 au 20/02/2027")):
            self.assertEqual(self.read(html), [])

    def test_dates_outside_anchor_not_borrowed(self):
        self.assertEqual(self.read(card(dates="") + "<p>22/10/2027 au 23/10/2027</p>"), [])

    def test_conflicting_same_link_does_not_create_two_editions(self):
        self.assertEqual(self.read(card() + card(
            title="Northern Festival 2027",
            dates="12/11/2027 au 13/11/2027")), [])


if __name__ == "__main__":
    unittest.main()
