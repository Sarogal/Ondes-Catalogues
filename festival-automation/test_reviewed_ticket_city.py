"""Reviewed pair city proof is independent of the artist list and fail-closed."""
from copy import deepcopy
import json
import unittest

from test_reviewed_ticket_edition import INSTITUTION_LIVE, TICKET_LIVE, LEAD, TODAY
from grossesondes_reviewed_ticket_edition import (
    private_proposal, independently_verify, independently_verify_city,
)
from future_city_preflight import exact_city_from_official_site, review


def fetch(url):
    if url == LEAD["source_url"]:
        return TICKET_LIVE
    if url == private_proposal(LEAD["id"], TODAY)["source"]:
        return INSTITUTION_LIVE
    raise AssertionError("Unexpected URL " + url)


def published_row():
    return independently_verify(private_proposal(LEAD["id"], TODAY), TODAY, fetch)


class ReviewedTicketCityTests(unittest.TestCase):
    def test_exact_signed_pair_only_no_platform_crawl(self):
        row = published_row()
        calls = []
        claim = exact_city_from_official_site(row, lambda u: calls.append(u) or fetch(u))
        self.assertEqual(calls, [row["source"], row["officialSite"]])
        self.assertEqual(claim, {"slug": row["slug"], "city": "Fontenay-le-Comte",
                                 "source": row["officialSite"]})
        for altered in (dict(row, source="https://other.invalid"),
                        dict(row, startDate="2027-03-25"),
                        dict(row, officialSite="https://shotgun.live/fr/festivals/other"),
                        dict(row, status="Annulé"), dict(row, city="Chemillé-en-Anjou")):
            self.assertIsNone(exact_city_from_official_site(altered, lambda u: self.fail(u)))

    def test_geography_independent_of_lineup_and_date_city_veto(self):
        row = published_row()
        def with_ticket(html):
            return independently_verify_city(row, lambda u: html if u == row["officialSite"] else INSTITUTION_LIVE)
        self.assertIsNotNone(with_ticket(TICKET_LIVE.replace("Spleen", "Other")))
        for html in (
            TICKET_LIVE.replace("Fontenay-le-Comte", "Chemillé-en-Anjou"),
            TICKET_LIVE.replace("26 et 27 mars 2027", "27 et 28 mars 2027"),
            TICKET_LIVE.replace("Espace René Cassin – La Gare", "Autre salle"),
            TICKET_LIVE + "<p>Annulé</p>",
        ):
            self.assertIsNone(with_ticket(html))
        # A conflicting structured locality cannot be ignored in favour of
        # nearby visible claims.
        data = {"@type": "MusicEvent", "name": "Ragefest 2027",
                "startDate": "2027-03-26", "endDate": "2027-03-27",
                "location": {"@type": "Place", "address": {"addressLocality": "Autre ville",
                                                            "addressCountry": "FR"}}}
        self.assertIsNone(with_ticket(TICKET_LIVE + '<script type="application/ld+json">' + json.dumps(data) + "</script>"))

    def test_two_days_private_city_selection(self):
        row = published_row()
        catalogue = {"schema": 1, "festivals": [row]}
        state = {"schema": "grossesondes.source-watch.v1"}
        first = review(state, catalogue, TODAY, fetcher=fetch, limit=1)
        self.assertEqual(first["two_day_stable"], 0)
        second = review(state, catalogue, "2026-12-29", fetcher=fetch, limit=1)
        self.assertEqual(second["two_day_stable"], 1)
        self.assertFalse(second["publication_authorized"])
        self.assertFalse(row["showOnMap"])
        self.assertIsNone(row["lat"])


if __name__ == "__main__":
    unittest.main()
