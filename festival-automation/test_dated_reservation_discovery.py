"""Dated reservation CTA discovery and existing location proof boundary."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parent))
from dns_pinned_https import safe_public_url
from official_ticket_offer_links import visible_dated_reservation_links
from ticket_provider_probe import independently_linked_location

SITE = "https://festival-exemple.fr/"
VENDOR = "https://www.helloasso.com/associations/example/evenements/festival-exemple-2027-4eme-edition"
DAY = "2026-12-13"
ROW = {"slug": "festival-exemple-2027", "name": "Festival Exemple 2027",
       "officialSite": SITE, "startDate": "2027-09-11", "endDate": "2027-09-11",
       "status": "Annoncé"}
HOME = ('<main><p>Préparez-vous pour le 11 septembre 2027 ! '
        'Réservez sans attendre vos billets !</p><div><a href="' + VENDOR +
        '"><span>Click ici pour réserver</span></a></div></main>')


class DatedReservationDiscoveryTests(unittest.TestCase):
    def links(self, html, row=ROW):
        return visible_dated_reservation_links(
            html, SITE, row, lambda u: safe_public_url(u) == u)

    def test_exact_current_date_and_numbered_seller_event_path(self):
        self.assertEqual(self.links(HOME), [VENDOR])
        self.assertEqual(self.links(HOME.replace("Click ici", "Clique ici")), [VENDOR])
        self.assertEqual(self.links(HOME.replace("Click ici", "Clique ici").replace("11 septembre", "12 septembre")), [])
        for bad in (
            HOME.replace("11 septembre", "12 septembre"),
            HOME.replace("septembre 2027", "septembre 2026"),
            HOME.replace("festival-exemple-2027", "other-festival-2027"),
            HOME.replace("4eme-edition", "afterparty"),
            HOME.replace("helloasso.com", "helloasso.com.evil.example"),
            HOME.replace("edition\"", "edition?token=hidden\""),
            HOME.replace("<a href", "<a hidden href"),
            HOME.replace("<p>", "<p hidden>"),
            HOME.replace("<main>", "<nav>").replace("</main>", "</nav>"),
            HOME + "<p>Rendez-vous le 12 septembre 2027</p>",
            HOME + "<p>Festival annulé</p>",
        ):
            with self.subTest(bad=bad):
                self.assertEqual(self.links(bad), [])
        self.assertEqual(self.links(HOME, dict(ROW, endDate="2027-09-12")), [])

    def test_existing_independent_location_proof_remains_required(self):
        event = {"@type": "MusicEvent", "name": "Festival Exemple 2027",
                 "startDate": ROW["startDate"], "endDate": ROW["endDate"],
                 "location": {"@type": "Place", "name": "Salle Exemple",
                              "address": {"@type": "PostalAddress",
                                          "addressCountry": "FR",
                                          "addressLocality": "Douai",
                                          "postalCode": "59500"}}}
        pages = {SITE: HOME, VENDOR: '<script type="application/ld+json">' +
                 json.dumps(event) + "</script>"}
        calls, diagnostic = [], {}
        def fetch(url):
            calls.append(url)
            return pages[url]
        proof = independently_linked_location(ROW, DAY, fetch=fetch, diagnostic=diagnostic)
        self.assertEqual(calls, [SITE, VENDOR])
        self.assertEqual(diagnostic["dated_reservation_links"], 1)
        self.assertEqual(proof["edition_location_review_only"]["city"], "Douai")
        self.assertFalse(proof["publication_authorized"])
        pages[VENDOR] = "<p>Salle Exemple, Douai</p>"
        self.assertIsNone(independently_linked_location(ROW, DAY, fetch=fetch,
                                                       diagnostic=diagnostic))
        self.assertEqual(diagnostic["outcome"], "VENDOR_EXACT_LOCATION_UNPROVEN")

    def test_fetch_failure_is_classified_without_disclosing_details(self):
        from dns_pinned_https import OfficialHTTPStatusError, OfficialHTMLSizeError
        diagnostic = {}
        for failure, category, status in (
            (OfficialHTTPStatusError(429), "HTTP_STATUS", 429),
            (OfficialHTTPStatusError(403), "HTTP_STATUS", 403),
            (OfficialHTMLSizeError("PRIVATE"), "HTML_SIZE_LIMIT", None),
            (TimeoutError("PRIVATE"), "TIMEOUT", None),
            (OSError("PRIVATE"), "TRANSPORT", None),
            (ValueError("PRIVATE"), "REJECTED_OR_INVALID_RESPONSE", None),
            (UnicodeError("PRIVATE"), "ENCODING", None),
        ):
            with self.subTest(category=category, status=status):
                calls = []
                def fetch(url):
                    calls.append(url)
                    if url == SITE:
                        return HOME
                    raise failure
                self.assertIsNone(independently_linked_location(
                    ROW, DAY, fetch=fetch, diagnostic=diagnostic))
                self.assertEqual(calls, [SITE, VENDOR])
                self.assertEqual(diagnostic["outcome"], "VENDOR_FETCH_FAILED")
                self.assertEqual(diagnostic["fetch_failure"], category)
                self.assertEqual(diagnostic.get("http_status"), status)
                self.assertNotIn("PRIVATE", str(diagnostic))
                self.assertNotIn(VENDOR, str(diagnostic))
        self.assertIsNone(independently_linked_location(
            ROW, DAY, fetch={SITE: HOME, VENDOR: "<p>Not proof</p>"}.__getitem__,
            diagnostic=diagnostic))
        self.assertEqual(diagnostic["outcome"], "VENDOR_EXACT_LOCATION_UNPROVEN")
        self.assertNotIn("fetch_failure", diagnostic)
        self.assertNotIn("http_status", diagnostic)

    def test_conflicting_visible_destinations_do_not_consume_vendor_budget(self):
        raw = HOME + HOME.replace(VENDOR, "https://www.billetweb.fr/festival-exemple-2027")
        calls, diagnostic = [], {}
        def fetch(url):
            calls.append(url)
            return raw
        self.assertIsNone(independently_linked_location(ROW, DAY, fetch=fetch,
                                                       diagnostic=diagnostic))
        self.assertEqual(calls, [SITE])
        self.assertEqual(diagnostic["outcome"], "AMBIGUOUS_EDITION_LINK")


if __name__ == "__main__":
    unittest.main()
