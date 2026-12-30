import copy
from datetime import date
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "automation" / "concerts"))
from automation.concerts import adaptive_review_receipt as receipt, adaptive_candidate_origins as origins
from automation.concerts import official_recheck

TODAY = date(2026, 12, 31)
OBS = "2026-12-30T12:00:00+00:00"
ARCHIVE = "2026-12-30T12:01:00+00:00"


class ReviewReceiptTests(unittest.TestCase):
    def setUp(self):
        self.c = dict(candidateId="c1", source="agenda_officiel_rex_genre",
                      sourceUrl="https://www.lerextoulouse.com/events/fixture", date="2027-01-21",
                      name="Band", leadArtist="Band", venue="Le Rex", city="Toulouse",
                      publicationAllowed=False, reviewRequired=True, reviewBucket="genre_tag_review")
        self.origin = dict(schema=origins.SCHEMA, sourceId="a", identityDigest=origins.digest(self.c),
                           observedAt=OBS, scanSlot=0)
        self.row = dict(candidateId="c1", status="pending_review", firstSeenAt=ARCHIVE,
                        lastSeenAt=ARCHIVE, stableObservations=1, candidate=self.c,
                        firstDiscoveryOrigin=copy.deepcopy(self.origin),
                        latestDiscoveryOrigin=copy.deepcopy(self.origin))
        self.approval = dict(reviewDecision="approved", reviewedAt=TODAY.isoformat(),
                             reviewedBy="automated-official-recheck", officialEvidence=[{"url":self.c["sourceUrl"]}],
                             event=dict(id="e1", date=self.c["date"], officialUrl=self.c["sourceUrl"],
                                        status="confirmed", artistIds=["band"]), newArtists=[])
        self.ledger = dict(schema="grossesondes.concert.approvals.v1", approvals=[self.approval])

    def build(self):
        return receipt.proposal_receipt(self.row, self.c, self.approval, TODAY)

    def test_exact_receipt_matches_committed_snapshot(self):
        before = copy.deepcopy((self.row, self.approval))
        r = self.build()
        self.assertEqual(r["sourceId"], "a")
        self.assertEqual(r["eventId"], "e1")
        self.assertTrue(receipt.committed_match(r, self.ledger))
        self.assertEqual(before, (self.row, self.approval))

    def test_uncommitted_and_changed_approval_never_match(self):
        r = self.build()
        self.assertFalse(receipt.committed_match(r, {**self.ledger, "approvals": []}))
        self.approval["officialEvidence"][0]["url"] += "-changed"
        self.assertFalse(receipt.committed_match(r, self.ledger))

    def test_multiple_approvals_or_revocation(self):
        r = self.build()
        self.assertFalse(receipt.committed_match(r, {**self.ledger, "approvals": [self.approval] * 2}))
        self.approval["reviewDecision"] = "rejected"
        self.assertFalse(receipt.committed_match(r, self.ledger))

    def test_historical_no_origins(self):
        self.row.pop("firstDiscoveryOrigin")
        self.assertIsNone(self.build())

    def test_changed_source(self):
        self.row["latestDiscoveryOrigin"]["sourceId"] = "b"
        self.assertIsNone(self.build())

    def test_changed_identity(self):
        self.c["name"] += " + Guest"
        self.assertIsNone(self.build())

    def test_changed_event_pair(self):
        self.approval["event"]["date"] = "2027-01-22"
        self.assertIsNone(self.build())

    def test_future_origin_and_review_day(self):
        self.row["latestDiscoveryOrigin"]["observedAt"] = "2027-01-01T10:00:00+00:00"
        self.assertIsNone(self.build())

    def test_invalid_transport_origin_metadata_is_unknown(self):
        self.row["latestDiscoveryOrigin"]["scanSlot"] = True
        self.assertIsNone(self.build())

    def test_receipt_candidate_requires_review_quarantine(self):
        self.c["publicationAllowed"] = True
        self.assertIsNone(self.build())

    def test_revoked_candidate(self):
        self.row["status"] = "rejected"
        self.assertIsNone(self.build())

    def test_official_recheck_proposal_preserves_existing_decision_contract(self):
        registry = {"items": {"c1": self.row}}
        catalogue = dict(schemaVersion=1, mode="preview-public-unlisted",
                         artists=[], venues=[], events=[])
        initial = {**self.ledger, "approvals": []}
        fetch = mock.Mock(return_value="<html/>")
        with mock.patch.object(official_recheck, "verify", return_value=self.approval):
            out, report = official_recheck.process(registry, catalogue, initial, TODAY, fetch=fetch)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(out["approvals"], [self.approval])
        self.assertEqual(initial["approvals"], [])
        self.assertEqual(report["newApprovals"], ["e1"])
        r = report["results"][0]["sourceProposalReceipt"]
        self.assertTrue(receipt.committed_match(r, out))
        # Invalid optional origin metadata does not change approvals.
        self.row.pop("latestDiscoveryOrigin")
        with mock.patch.object(official_recheck, "verify", return_value=self.approval):
            out2, report2 = official_recheck.process(registry, catalogue, initial, TODAY, fetch=fetch)
        self.assertEqual(out2, out)
        self.assertNotIn("sourceProposalReceipt", report2["results"][0])
