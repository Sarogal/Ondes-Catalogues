import copy
from datetime import date
import unittest

from automation.concerts import adaptive_source_results as source_results
from automation.concerts import adaptive_candidate_origins as origins
from automation.concerts import adaptive_review_receipt as receipt
from automation.concerts.adaptive_outcomes import MARKER, reconcile


class SourceResultsTests(unittest.TestCase):
    def setUp(self):
        self.event = dict(id="event", date="2027-01-21", officialUrl="https://example.test/event",
                          title="Band", venueId="venue", artistIds=["band"], genres=[],
                          status="confirmed", sourceType="salle")
        candidate = dict(candidateId="candidate", source="fixture", sourceUrl=self.event["officialUrl"],
                         date=self.event["date"], name="Band", publicationAllowed=False, reviewRequired=True)
        origin = dict(schema=origins.SCHEMA, sourceId="source", identityDigest=origins.digest(candidate),
                      observedAt="2026-12-29T10:00:00+00:00", scanSlot=0)
        row = dict(candidateId="candidate", status="pending_review", firstSeenAt="2026-12-29T10:01:00Z",
                   lastSeenAt="2026-12-29T10:01:00Z", candidate=candidate,
                   firstDiscoveryOrigin=copy.deepcopy(origin), latestDiscoveryOrigin=copy.deepcopy(origin))
        self.review_registry = dict(schema="grossesondes.concert.intake.v1", items={"candidate": row})
        self.current_registry = copy.deepcopy(self.review_registry)
        self.approval = dict(reviewDecision="approved", reviewedBy="automated-official-recheck",
                             reviewedAt="2026-12-30", event=copy.deepcopy(self.event),
                             officialEvidence=[dict(url=self.event["officialUrl"])])
        self.ledger = dict(schema="grossesondes.concert.approvals.v1", approvals=[self.approval])
        self.review = dict(newApprovals=["event"], results=[dict(status="approved",
                           candidateId="candidate",id="event",
                           sourceProposalReceipt=receipt.proposal_receipt(row, candidate, self.approval,
                                                                         date(2026,12,30)))])
        self.baseline = dict(schemaVersion=1, updatedAt="2026-12-29", events=[])
        self.current = dict(schemaVersion=1, updatedAt="2026-12-30", events=[
            {**copy.deepcopy(self.event), "history": [dict(date="2026-12-30", change=MARKER)]}])
        self.sources = dict(schema="grossesondes.concert.sourcelist.v1", venues=[dict(id="source")])

    def report(self, deployed=None):
        inputs = (self.review_registry, self.current_registry, self.review, self.ledger,
                  self.baseline, self.current, self.sources, deployed)
        before = copy.deepcopy(inputs)
        out = source_results.build(*inputs)
        self.assertEqual(inputs, before)
        self.assertIsNone(out["sourceRewards"])
        self.assertFalse(out["publicationAllowed"])
        return out

    def test_exact_source_delta_and_deployment(self):
        result = self.report(copy.deepcopy(self.current))
        self.assertEqual(result["sourceAttributedDeltas"], 1)
        self.assertEqual(result["sources"]["source"]["catalogueDeltaObserved"], 1)
        self.assertEqual(result["sources"]["source"]["alsoObservedInSuppliedDeployment"], 1)
        self.assertEqual(result["evidence"][0]["eventId"], "event")
        self.assertEqual(result, self.report(copy.deepcopy(self.current)))

    def test_missing_deployment_distinct(self):
        result = self.report(self.baseline)
        self.assertEqual(result["sourceAttributedDeltas"], 1)
        self.assertEqual(result["sources"]["source"]["alsoObservedInSuppliedDeployment"], 0)

    def test_unpublished_approval_never_rewarded(self):
        self.current["events"].clear()
        result = self.report()
        self.assertEqual(result["sourceAttributedDeltas"], 0)
        self.assertEqual(result["outcomes"], {"approved_not_observed":1})

    def test_existing_event_never_rewarded(self):
        self.baseline["events"] = copy.deepcopy(self.current["events"])
        self.assertEqual(self.report()["evidence"], [])

    def test_missing_receipt_preserves_observed_delta(self):
        self.review["results"][0].pop("sourceProposalReceipt")
        out = self.report()
        self.assertEqual(out["unattributedReasons"], {"no_unique_proposal_receipt":1})
        self.assertEqual(out["outcomes"]["observed_catalogue_delta"], 1)

    def test_tampered_receipt_never_attributed(self):
        self.review["results"][0]["sourceProposalReceipt"]["sourceId"] = "other"
        self.assertEqual(self.report()["unattributedReasons"], {"receipt_not_reproducible":1})

    def test_approval_changed_after_proposal(self):
        self.approval["officialEvidence"][0]["notes"] = "new"
        self.assertEqual(self.report()["unattributedReasons"], {"receipt_not_reproducible":1})

    def test_current_candidate_identity_changed(self):
        self.current_registry["items"]["candidate"]["candidate"]["name"] = "Different"
        self.assertEqual(self.report()["unattributedReasons"], {"candidate_changed_or_revoked":1})

    def test_rejected_candidate_never_attributed(self):
        self.current_registry["items"]["candidate"]["status"] = "rejected"
        self.assertEqual(self.report()["outcomes"], {"unresolved_candidate":1})

    def test_current_origin_changed_or_unknown(self):
        for changed in ("other", None):
            row = self.current_registry["items"]["candidate"]
            row["latestDiscoveryOrigin"] = (dict(row["firstDiscoveryOrigin"], sourceId=changed)
                                             if changed else None)
            self.assertEqual(self.report()["unattributedReasons"], {"current_origin_no_longer_consistent":1})

    def test_unregistered_or_duplicate_source(self):
        for venues in ([], [dict(id="source"),dict(id="source")]):
            self.sources["venues"] = venues
            self.assertEqual(self.report()["unattributedReasons"], {"source_not_unique_in_registry":1})

    def test_duplicate_proposal_never_attributed(self):
        self.review["results"].append(copy.deepcopy(self.review["results"][0]))
        self.assertEqual(self.report()["outcomes"], {"ambiguous_review":1})

    def test_aggregate_reconcile_remains_private_id_free(self):
        out = reconcile(self.current_registry, self.review, self.ledger, self.baseline, self.current)
        self.assertNotIn("evidence", out)
        self.assertEqual(out["sourceRewards"], None)
        self.assertEqual(out["outcomes"], {"observed_catalogue_delta":1})
