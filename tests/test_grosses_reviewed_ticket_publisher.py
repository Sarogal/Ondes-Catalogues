"""Reviewed pair feeds the real stage/cloud candidate without public patches."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "festival-automation"))

from grossesondes_cloud_sync import collect_registered_linked_sources, build_candidate
from grossesondes_reviewed_ticket_edition import private_proposal
from test_reviewed_ticket_edition import INSTITUTION_LIVE, TICKET_LIVE, LEAD, TODAY
from test_grosses_stage import fixtures
from test_reviewed_ticket_city import fetch as pair_fetch, published_row
from future_city_preflight import review as city_observe
from grossesondes_stage import published_patch_duplicate


class ReviewedTicketPublisherTests(unittest.TestCase):
    def test_candidate_only_after_fresh_pair_and_no_geo_bypass(self):
        cal, history, patch = fixtures()
        row = private_proposal(LEAD["id"], TODAY)
        patch["additions"] = [row]
        patch["updates"] = []
        before = {"festivals.json": cal, "festival-history.json": history}
        held, report = build_candidate(before, before, patch, {}, TODAY,
                                       trusted_published=True)
        self.assertNotIn(row["slug"], report["accepted_additions"])
        calls = []
        def fetch(url):
            calls.append(url)
            return INSTITUTION_LIVE if url == row["source"] else TICKET_LIVE
        sources = collect_registered_linked_sources(
            patch, set(), TODAY, reviewed_ticket_fetch=fetch)
        self.assertEqual(calls, row["evidence"])
        staged, report = build_candidate(before, before, patch, sources,
                                          TODAY, trusted_published=True)
        self.assertIn(row["slug"], report["accepted_additions"])
        actual = next(r for r in staged["festivals"] if r["slug"] == row["slug"])
        self.assertEqual(actual["bands"], 10)
        self.assertFalse(actual["showOnMap"])
        self.assertIsNone(actual["lat"])
        self.assertNotIn("proofMode", actual)
        self.assertEqual(collect_registered_linked_sources(
            patch, {row["slug"]}, TODAY, reviewed_ticket_fetch=fetch), {})
        self.assertEqual(calls, row["evidence"])


    def test_signed_edition_can_receive_independent_commune_marker(self):
        cal, history, patch = fixtures()
        private = private_proposal(LEAD["id"], TODAY)
        patch["additions"] = [private]
        patch["updates"] = []
        row = published_row()
        published = dict(cal, festivals=list(cal["festivals"]) + [row])
        state = {"schema": "grossesondes.source-watch.v1"}
        # Select the new row alone in this synthetic private observation.
        single = {"schema": 1, "festivals": [row]}
        city_observe(state, single, TODAY, fetcher=pair_fetch, limit=1)
        report = city_observe(state, single, "2026-12-29", fetcher=pair_fetch, limit=1)
        government_calls = []
        def government(url):
            government_calls.append(url)
            # Synthetic administrative response, not a production coordinate.
            return {"type": "FeatureCollection", "features": [{
                "type": "Feature",
                "properties": {"nom": "Fontenay-le-Comte", "code": "85092", "codeDepartement": "85"},
                "geometry": {"type": "Point", "coordinates": [-0.8, 46.46]},
            }]}
        before = {"festivals.json": cal, "festival-history.json": history}
        signed = {"festivals.json": published, "festival-history.json": history}
        candidate, result = build_candidate(
            before, signed, patch, {}, "2026-12-29", trusted_published=True,
            city_review=report, city_fetcher=pair_fetch, city_admin_reader=government)
        self.assertIn(row["slug"], result["future_city_publisher"]["accepted_city_updates"])
        self.assertEqual(len(government_calls), 1)
        pin = next(r for r in candidate["festivals"] if r["slug"] == row["slug"])
        self.assertTrue(pin["showOnMap"])
        self.assertEqual(pin["geoPrecision"], "commune")
        self.assertEqual(pin["lineup"], row["lineup"])
        self.assertIsNone(pin["venue"])
        self.assertIsNot(pin.get("futureVenueConfirmed"), True)
        self.assertEqual(published_patch_duplicate(private, candidate), "ALREADY_PUBLISHED")
        # No city observation authorizes a different source or bypasses the
        # exact reviewed pair. A conflicting source must preserve signed data.
        held, details = build_candidate(
            before, signed, patch, {}, "2026-12-29", trusted_published=True,
            city_review=report, city_fetcher=lambda u: pair_fetch(u).replace("Fontenay-le-Comte", "Autre commune"),
            city_admin_reader=lambda _: self.fail("No admin lookup on conflict"))
        self.assertEqual(details["future_city_publisher"]["accepted_city_updates"], [])
        self.assertEqual(held["festivals"], signed["festivals.json"]["festivals"])


if __name__ == "__main__":
    unittest.main()
