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


if __name__ == "__main__":
    unittest.main()
