import json
import sys
from datetime import date
from pathlib import Path
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "festival-automation")]
from grossesondes_artist_event_pair_review import review_pair

SITE = "https://festival-exemple.fr/"
ARTIST = "https://groupe-exemple.fr/"
EVENT = ARTIST + "event-details/festival-exemple"
TICKET = SITE + "billetterie-2027"
ROW = {"name": "Festival Exemple 2027", "officialSite": SITE,
       "startDate": "2027-09-11", "endDate": "2027-09-11"}
ORGANIZER = ('<html><head><title>Festival Exemple</title></head><body><main>'
             '<h1>Festival Exemple 2027</h1><p>Prochaine édition le 11 septembre 2027</p>'
             '<a href="/billetterie-2027">Billetterie 2027</a></main></body></html>')
ARTIST_HTML = ('<main><h1>Festival Exemple</h1>'
               '<a href="' + TICKET + '">Acheter des billets</a>'
               '<h2>Heure et lieu</h2><p>11 sept. 2027, 19:30</p>'
               '<p>Salle polyvalente, 48230 Chanac, France</p>'
               '<h2>À propos</h2></main>')
ALLOW = b"User-agent: *\nDisallow:\n"


class ArtistEventPairReviewTests(unittest.TestCase):
    def run_pair(self, root=ORGANIZER, detail=ARTIST_HTML, robots=ALLOW, row=ROW):
        fetch = Mock(side_effect=lambda url, **kw: root if url == SITE else detail)
        reader = Mock(return_value=robots)
        result = review_pair(row, ARTIST, EVENT, "2026-12-14",
                             fetch=fetch, robots_reader=reader)
        return result, fetch, reader

    def test_pair_reads_only_two_pages_and_never_grants_authority(self):
        result, fetch, robots = self.run_pair()
        self.assertEqual(result["outcome"], "ARTIST_LOCATION_BACKLINK_REVIEW_ONLY")
        self.assertEqual([x.args[0] for x in fetch.call_args_list], [SITE, EVENT])
        self.assertTrue(all(x.kwargs == {"max_redirects": 0} for x in fetch.call_args_list))
        self.assertEqual(robots.call_count, 2)
        self.assertEqual(result["html_reads"], 2)
        self.assertFalse(result["publication_authorized"])
        self.assertFalse(result["artist_identity_authenticated"])
        self.assertFalse(result["event_location_confirmed"])
        for secret in ("Chanac", "48230", ARTIST, TICKET):
            self.assertNotIn(secret, str(result))

    def test_robots_and_organizer_gate_precede_artist_read(self):
        for robots in (None, b"<html>not robots</html>",
                       b"User-agent: *\nDisallow: /"):
            result, fetch, _ = self.run_pair(robots=robots)
            self.assertEqual(result["outcome"], "ORGANIZER_ROBOTS_HELD")
            fetch.assert_not_called()
        for root in (ORGANIZER.replace("11 septembre", "12 septembre"),
                     ORGANIZER.replace("Billetterie 2027", "Accueil"),
                     ORGANIZER.replace("/billetterie-2027", "https://other.fr/billetterie-2027"),
                     ORGANIZER.replace("</main>", "<p>Festival annulé</p></main>")):
            result, fetch, _ = self.run_pair(root=root)
            self.assertEqual(fetch.call_count, 1)
            self.assertFalse(result["publication_authorized"])
        fetch = Mock(return_value=ORGANIZER)
        result = review_pair(ROW, ARTIST, EVENT, "2026-12-14", fetch=fetch,
                             robots_reader=Mock(side_effect=[ALLOW, b"User-agent: *\nDisallow: /"]))
        self.assertEqual(result["outcome"], "ARTIST_ROBOTS_HELD")
        fetch.assert_called_once_with(SITE, max_redirects=0)

    def test_robots_diagnostic_distinguishes_holds_without_fetching(self):
        from dns_pinned_https import OfficialHTTPStatusError
        from grossesondes_artist_event_pair_review import robots_verdict
        for status in (301, 403, 429, 503):
            fetch = Mock()
            reader = Mock(side_effect=OfficialHTTPStatusError(status))
            result = review_pair(ROW, ARTIST, EVENT, "2026-12-14",
                                 fetch=fetch, robots_reader=reader)
            self.assertEqual(result["outcome"], "ORGANIZER_ROBOTS_HELD")
            self.assertEqual(result["organizer_robots"],
                             {"outcome": "ROBOTS_HTTP_STATUS", "http_status": status,
                              "allowed": False})
            fetch.assert_not_called()
        for body, expected in (
                (("ROBOTS_MIME_REJECTED", None), "ROBOTS_MIME_REJECTED"),
                (("ROBOTS_ENCODING_REJECTED", None), "ROBOTS_ENCODING_REJECTED"),
                (("ROBOTS_SIZE_REJECTED", None), "ROBOTS_SIZE_REJECTED"),
                (b"<html>not robots</html>", "ROBOTS_INVALID"),
                (None, "ROBOTS_UNAVAILABLE"),
                (b"User-agent: *\nDisallow: /", "ROBOTS_DISALLOWED")):
            verdict = robots_verdict(SITE, Mock(return_value=body))
            self.assertEqual(verdict, {"outcome": expected, "allowed": False})
        self.assertEqual(robots_verdict(SITE, Mock(return_value=("ROBOTS_READ", ALLOW))),
                         {"outcome": "ROBOTS_ALLOWED", "allowed": True})

    def test_sitemap_only_policy_is_valid_without_ignoring_exclusions(self):
        from grossesondes_artist_event_pair_review import robots_verdict
        valid = b"# Site map\nSitemap: https://festival-exemple.fr/sitemap.xml\n"
        self.assertEqual(robots_verdict(SITE, Mock(return_value=valid)),
                         {"outcome": "ROBOTS_SITEMAP_ONLY_ALLOWED", "allowed": True})
        result, fetch, reader = self.run_pair()
        self.assertEqual(result["outcome"], "ARTIST_LOCATION_BACKLINK_REVIEW_ONLY")
        fetch.reset_mock()
        result = review_pair(ROW, ARTIST, EVENT, "2026-12-14",
                             fetch=fetch, robots_reader=Mock(side_effect=[valid, ALLOW]))
        self.assertEqual(result["outcome"], "ARTIST_LOCATION_BACKLINK_REVIEW_ONLY")
        self.assertEqual(fetch.call_count, 2)
        for body in (b"Disallow: /", valid + b"Disallow: /\n",
                     valid + b"unknown line\n", valid + b"User-agent: *\nDisallow: /\n",
                     valid + b"\x00"):
            verdict = robots_verdict(SITE, Mock(return_value=body))
            self.assertFalse(verdict["allowed"], body)

    def test_common_policy_allows_absent_or_empty_without_ignoring_denials(self):
        from dns_pinned_https import OfficialHTTPStatusError
        from grossesondes_artist_event_pair_review import robots_verdict
        self.assertEqual(robots_verdict(SITE, Mock(side_effect=OfficialHTTPStatusError(404))),
                         {"outcome": "ROBOTS_ABSENT_ALLOWED", "http_status": 404, "allowed": True})
        for body in (b"", b" ", b"# comment only"):
            self.assertEqual(robots_verdict(SITE, Mock(return_value=body)),
                             {"outcome": "ROBOTS_EMPTY_ALLOWED", "allowed": True})
        result, fetch, reader = self.run_pair(row=dict(ROW, officialSite="https://sueurdemetal.com/"))
        self.assertEqual(result["outcome"], "INELIGIBLE")
        fetch.assert_not_called()
        reader.assert_not_called()

    def test_mismatch_and_cancelled_row(self):
        result, fetch, _ = self.run_pair(detail=ARTIST_HTML.replace("11 sept.", "12 sept."))
        self.assertEqual(result["outcome"], "ARTIST_DETAIL_UNPROVEN")
        self.assertEqual(fetch.call_count, 2)
        result, fetch, _ = self.run_pair(row=dict(ROW, cancelled=True))
        self.assertEqual(result["outcome"], "INELIGIBLE")
        fetch.assert_not_called()


def live_regression():
    # Fixed, previously inspected public regression pair; never a source
    # registry, trusted artist admission or arbitrary URL parameter.
    catalogue = json.loads((ROOT / "docs/grossesondes/festivals.json").read_text(encoding="utf-8"))
    rows = [r for r in catalogue["festivals"] if r.get("slug") == "nuclear-fest-2027"]
    if len(rows) != 1 or rows[0].get("officialSite") != "https://www.nuclearfest.fr/":
        print(json.dumps({"outcome": "SIGNED_REGRESSION_ROW_UNAVAILABLE",
                          "publication_authorized": False}))
        return
    print(json.dumps(review_pair(rows[0], "https://www.aliore.fr/",
          "https://www.aliore.fr/event-details/nuclear-fest",
          date.today().isoformat()), indent=2))


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        live_regression()
    else:
        unittest.main()
