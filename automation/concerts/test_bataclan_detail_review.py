"""Synthetic tests based on the observed official Bataclan event header."""
import datetime as dt
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bataclan_detail_review as p

TODAY = dt.date(2026, 12, 18)
URL = "https://www.bataclan.fr/evenement/alpha-beta_2027-04-12"
SOURCE = {"id": p.SOURCE_ID, "url": p.AGENDA, "name": "Le Bataclan",
          "city": "Paris", "department": "75", "priority": "P2",
          "publish_automatically": False}
RAW = {"@context": "https://schema.org", "@type": "Event",
       "name": "ALPHA + BETA", "startDate": "2027-04-12T17:00:00.000Z",
       "eventStatus": p.STATUS,
       "location": {"name": "Bataclan", "address": {
           "addressLocality": "Paris", "addressCountry": "FR", "postalCode": "75011"}}}
HEADER = ('<main><div class="container"><div class="mb-6 sm:mb-20 relative a-landing">'
          '<div class="flex flex-col-reverse space-y-2 sm:space-y-10 space-y-reverse sm:space-y-reverse">'
          '<div class="sm:flex justify-between items-center sm:space-x-8"><div class="sm:flex">'
          '<h1 class="o-h5 sm:o-h2 uppercase">ALPHA</h1>'
          '<ul class="sm:ml-6 mt-3 space-y-2 leading-none"><li>+ BETA</li></ul>'
          '</div></div><div class="o-h6 sm:o-h5">12 avril 2027 - 19h00</div>'
          '</div></div></div><aside>OTHER GROUP</aside></main>')


def page(raw=RAW, header=HEADER):
    return '<script type="application/ld+json">' + json.dumps(raw) + '</script>' + header


class BataclanReviewTests(unittest.TestCase):
    def test_bill_and_current_date_confirmed(self):
        self.assertEqual(p.visible_bill(HEADER, URL, SOURCE, RAW, TODAY),
                         ("2027-04-12", ["ALPHA", "BETA"]))
        # An outdated URL date does not override the live event date.
        self.assertEqual(p.visible_bill(HEADER, URL.replace("2027-04-12", "2026-01-01"),
                                        SOURCE, RAW, TODAY),
                         ("2027-04-12", ["ALPHA", "BETA"]))

    def test_headliner_only_jsonld_can_be_completed_for_review(self):
        raw = dict(RAW, name="ALPHA")
        record = {"candidateId": "same", "date": "2027-04-12", "name": "ALPHA",
                  "leadArtist": "ALPHA", "structuredPerformerProof": "missing_review_only"}
        result = p.enrich(record, HEADER, URL, SOURCE, raw, TODAY)
        self.assertEqual(result["leadArtist"], "ALPHA + BETA")
        self.assertEqual(result["candidateId"], "same")
        self.assertEqual(result["structuredPerformerProof"], "missing_review_only")
        self.assertTrue(result["lineupToConfirm"])
        self.assertTrue(result["reviewRequired"])
        self.assertFalse(result["publicationAllowed"])
        self.assertNotIn("classification", result)
        self.assertIsNone(p.enrich(dict(record, structuredPerformerProof="typed"),
                                   HEADER, URL, SOURCE, raw, TODAY))

    def test_real_date_suffix_and_nbsp_are_accepted(self):
        self.assertEqual(p.visible_bill(HEADER.replace("+ BETA", "+&nbsp;BETA"),
                                        URL, SOURCE, RAW, TODAY),
                         ("2027-04-12", ["ALPHA", "BETA"]))

    def test_multiple_and_single_visible_artists(self):
        multiple = HEADER.replace("<li>+ BETA</li>", "<li>+ BETA</li><li>+ GAMMA</li>")
        self.assertEqual(p.visible_bill(multiple, URL, SOURCE,
                                        dict(RAW, name="ALPHA"), TODAY)[1],
                         ["ALPHA", "BETA", "GAMMA"])
        solo = HEADER.replace('<ul class="sm:ml-6 mt-3 space-y-2 leading-none"><li>+ BETA</li></ul>', "")
        self.assertEqual(p.visible_bill(solo, URL, SOURCE, dict(RAW, name="ALPHA"), TODAY)[1],
                         ["ALPHA"])

    def test_conflicts_and_unresolved_names_not_enriched(self):
        for html in (HEADER.replace("12 avril", "13 avril"),
                     HEADER.replace("12 avril", "Mardi 12 avril"),
                     HEADER.replace("2027 -", "2028 -"),
                     HEADER.replace("+ BETA", "+ TBA"),
                     HEADER.replace("+ BETA", "BETA"),
                     HEADER.replace("<li>+ BETA", "<li hidden>+ BETA"),
                     HEADER.replace("ALPHA</h1>", "ALPHA reporté</h1>")):
            with self.subTest(html=html):
                self.assertIsNone(p.visible_bill(html, URL, SOURCE, RAW, TODAY))
        self.assertIsNone(p.visible_bill(HEADER, URL, SOURCE, dict(RAW, name="OTHER"), TODAY))
        self.assertIsNone(p.visible_bill(HEADER, URL, SOURCE, RAW, dt.date(2027, 4, 13)))

    def test_invalid_source_and_event_status(self):
        for raw in (dict(RAW, eventStatus="https://schema.org/EventCancelled"),
                    dict(RAW, eventStatus="https://schema.org/EventPostponed"),
                    dict(RAW, location={"name": "Other Venue", "address": RAW["location"]["address"]})):
            self.assertIsNone(p.visible_bill(HEADER, URL, SOURCE, raw, TODAY))
        self.assertIsNone(p.visible_bill(HEADER, URL, dict(SOURCE, publish_automatically=True), RAW, TODAY))

    def test_navigation_only_real_first_party_details(self):
        self.assertEqual(p.detail_links([p.AGENDA, URL, URL + "/", URL + "?filter=metal",
                         URL.replace("www.bataclan.fr", "example.com"), URL + "_en",
                         URL.replace("/evenement/", "/programmation/")]), [URL])

    def test_existing_rotation_and_candidate_identity(self):
        import discover
        listing = ('<a href="/programmation/">Programme</a><a href="/evenement/">Menu</a>'
                   '<a href="/programmation/?filter=concert">Filtre</a>'
                   '<a href="' + URL + '">Show</a><a href="' + URL + '/">Same</a>')
        calls = []
        raw = dict(RAW, name="ALPHA")
        def fetch(url, *args, **kwargs):
            calls.append(url)
            return (listing if url == p.AGENDA else page(raw)), url
        report = []
        with patch.object(discover, "download", side_effect=fetch), \
                patch.object(discover, "robots_allow", return_value=True):
            rows = discover.scan_venues({"venues": [SOURCE]}, set(), TODAY, report)
        self.assertEqual(calls, [p.AGENDA, URL])
        self.assertEqual(len(rows), 1)
        original = discover.venue_candidate(raw, SOURCE, URL, set(), TODAY.isoformat())
        self.assertEqual(rows[0]["candidateId"], original["candidateId"])
        self.assertEqual(rows[0]["leadArtist"], "ALPHA + BETA")
        self.assertFalse(rows[0]["publicationAllowed"])
        self.assertEqual(report[0]["htmlVisibleBillLeads"], 1)

    def test_layout_change_preserves_legacy_candidate(self):
        import discover
        raw = dict(RAW, name="ALPHA")
        original = discover.venue_candidate(raw, SOURCE, URL, set(), TODAY.isoformat())
        self.assertIsNone(p.enrich(original, "<main>changed layout</main>",
                                   URL, SOURCE, raw, TODAY))
        self.assertEqual(original["leadArtist"], "ALPHA")


if __name__ == "__main__":
    unittest.main()
