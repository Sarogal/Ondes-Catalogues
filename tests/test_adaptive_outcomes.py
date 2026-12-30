import copy
import unittest

from automation.concerts.adaptive_outcomes import reconcile, MARKER


class OutcomeTests(unittest.TestCase):
    def setUp(self):
        self.event = dict(id="event", date="2027-01-21", officialUrl="https://example.test/event",
                          title="Band", venueId="venue", artistIds=["band"], genres=["metal"],
                          status="confirmed", sourceType="salle")
        candidate = dict(candidateId="candidate", sourceUrl=self.event["officialUrl"],
                         date=self.event["date"], publicationAllowed=False, reviewRequired=True)
        self.registry = dict(schema="grossesondes.concert.intake.v1", items={
            "candidate": dict(candidateId="candidate", status="pending_review",
                              firstSeenAt="2026-12-29T10:00:00Z", candidate=candidate)})
        self.review = dict(newApprovals=["event"], results=[
            dict(status="approved", candidateId="candidate", id="event")])
        self.ledger = dict(schema="grossesondes.concert.approvals.v1", approvals=[
            dict(reviewDecision="approved", reviewedBy="automated-official-recheck",
                 reviewedAt="2026-12-30", event=copy.deepcopy(self.event),
                 officialEvidence=[dict(url=self.event["officialUrl"])])])
        self.baseline = dict(schemaVersion=1, updatedAt="2026-12-29", events=[])
        self.current = dict(schemaVersion=1, updatedAt="2026-12-30", events=[
            {**copy.deepcopy(self.event), "history": [dict(date="2026-12-30", change=MARKER)]}])

    def run_report(self, deployed=None):
        args = (self.registry, self.review, self.ledger, self.baseline, self.current, deployed)
        before = copy.deepcopy(args)
        result = reconcile(*args)
        self.assertEqual(args, before)
        self.assertIsNone(result["sourceRewards"])
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["sourceAttributionAvailable"])
        return result

    def outcome(self, label):
        self.assertEqual(self.run_report()["outcomes"], {label: 1})

    def test_confirmed_delta_not_causal_credit(self):
        self.outcome("observed_catalogue_delta")
        self.assertTrue(self.run_report(copy.deepcopy(self.current))["deploymentCompared"])
        result = self.run_report(copy.deepcopy(self.current))
        self.assertEqual(result["outcomes"]["also_observed_in_supplied_deployment"], 1)

    def test_proposal_not_committed(self):
        self.ledger["approvals"].clear()
        self.outcome("proposal_not_in_ledger")

    def test_committed_not_public(self):
        self.current["events"].clear()
        self.outcome("approved_not_observed")

    def test_existing_different_id_and_url_same_slot(self):
        self.baseline["events"] = [{**self.event, "id": "old", "officialUrl": "https://example.test/old"}]
        self.outcome("present_or_colliding_before")

    def test_same_url_wrong_identity(self):
        self.current["events"][0]["artistIds"] = ["homonym"]
        self.outcome("unresolved_public_match")

    def test_duplicate_public(self):
        self.current["events"].append(copy.deepcopy(self.current["events"][0]))
        self.outcome("ambiguous_public_match")

    def test_no_genre_required_for_observation(self):
        self.current["events"][0]["genres"] = []
        self.ledger["approvals"][0]["event"]["genres"] = []
        self.outcome("observed_catalogue_delta")

    def test_new_public_same_slot_collision(self):
        self.current["events"].append({**self.event, "id": "duplicate", "officialUrl": "https://example.test/other"})
        self.outcome("ambiguous_public_match")

    def test_duplicate_review_binding(self):
        self.review["results"].append(copy.deepcopy(self.review["results"][0]))
        self.outcome("ambiguous_review")

    def test_revoked_candidate(self):
        self.registry["items"]["candidate"]["status"] = "rejected"
        self.outcome("unresolved_candidate")

    def test_changed_source(self):
        self.registry["items"]["candidate"]["candidate"]["sourceUrl"] += "-changed"
        self.outcome("unresolved_approval")

    def test_approval_without_proof(self):
        self.ledger["approvals"][0]["officialEvidence"] = []
        self.outcome("unresolved_approval")

    def test_preexisting_history(self):
        self.current["events"][0]["history"][0]["date"] = "2026-12-28"
        self.outcome("unresolved_public_match")

    def test_deployment_lag(self):
        self.assertNotIn("also_observed_in_supplied_deployment",
                         self.run_report(self.baseline)["outcomes"])

    def test_reversed_snapshot(self):
        self.baseline["updatedAt"] = "2026-12-31"
        with self.assertRaises(ValueError):
            self.run_report()

    def test_malformed_snapshot_fails_closed(self):
        self.current["events"] = None
        with self.assertRaises(ValueError):
            self.run_report()

    def test_cancelled_public_no_credit(self):
        self.current["events"][0]["status"] = "cancelled"
        self.outcome("unresolved_public_match")


if __name__ == "__main__":
    unittest.main()
