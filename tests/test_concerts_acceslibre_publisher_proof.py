"""New proof-type contract: exact independent replay, old rows unchanged."""
import copy
import datetime as dt
import unittest
from unittest import mock

from scripts import concert_existing_venue_geo_contract as contract
from scripts import concert_acceslibre_fresh_geo as fresh
from test_concerts_existing_venue_geo_contract import fixture, TODAY


def special_fixture():
    catalogue, proposal, _ = fixture()
    catalogue["events"] = []
    proposal.update(eventId=None, eventDate=None,
                    officialUrl=proposal["officialVenueSourceUrl"],
                    acceslibreEvidence={"id": "erp-1", "osmStreet": "rue Ancienne"})
    return catalogue, proposal, contract.signed_proposal(proposal, TODAY)


class AcceslibrePublisherProofTests(unittest.TestCase):
    def test_exact_fresh_replay_and_offline_history(self):
        catalogue, proposal, row = special_fixture()
        original = copy.deepcopy(catalogue)
        self.assertEqual(row["proofType"], contract.ACCESLIBRE_PROOF)
        with mock.patch.object(fresh, "verify", return_value=proposal) as verify:
            normalized, plans = contract.prepare(catalogue, {contract.KEY: [row]}, TODAY)
            verify.assert_called_once_with(row["officialUrl"], original["venues"][0], TODAY)
        self.assertEqual(contract.apply(normalized, plans), 1)
        self.assertEqual(catalogue, original)
        self.assertEqual(normalized["events"], original["events"])
        self.assertEqual(normalized["artists"], original["artists"])
        self.assertEqual(normalized["venues"][0], dict(original["venues"][0], **row["venuePatch"]))
        with mock.patch.object(fresh, "verify", side_effect=AssertionError("network")):
            replay, plans = contract.prepare(normalized, {contract.KEY: [row]},
                                             TODAY + dt.timedelta(days=30))
            self.assertEqual(contract.apply(replay, plans), 0)
        self.assertEqual(replay, normalized)

    def test_changed_directory_identity_or_normal_proof_cannot_replay_new_type(self):
        catalogue, proposal, row = special_fixture()
        altered = copy.deepcopy(proposal)
        altered["acceslibreEvidence"]["id"] = "erp-other"
        legacy = dict(proposal)
        del legacy["acceslibreEvidence"]
        for different in (altered, legacy):
            with self.assertRaisesRegex(ValueError, "disagrees"):
                contract.prepare(catalogue, {contract.KEY: [row]}, TODAY,
                                 verify_acceslibre=lambda *a: different)
        normalized, plans = contract.prepare(catalogue, {contract.KEY: [row]}, TODAY,
            verify_acceslibre=lambda *a: (_ for _ in ()).throw(OSError("offline")),
            defer_unavailable=True)
        self.assertEqual(contract.apply(normalized, plans), 0)
        self.assertEqual(normalized, catalogue)

    def test_invalid_standalone_proof_rejected_before_fetch(self):
        catalogue, proposal, row = special_fixture()
        for bad in (dict(row, eventId="invented"), dict(row, proofType=contract.STANDALONE_PROOF),
                    dict(row, acceslibreEvidence={"id": "", "osmStreet": "old"}),
                    dict(row, acceslibreEvidence={"id": "erp-1", "osmStreet": "rue des Jardins"})):
            with self.assertRaises(ValueError):
                contract.prepare(catalogue, {contract.KEY: [bad]}, TODAY,
                                 verify_acceslibre=lambda *a: self.fail("unexpected fetch"))

    def test_one_export_slot_rotates_and_defers_other_candidates(self):
        catalogue, proposal, row = special_fixture()
        other_venue = dict(catalogue["venues"][0], id="other")
        other = dict(proposal, venueId="other", originalVenue=other_venue)
        catalogue["venues"].append(other_venue)
        ledger = {contract.KEY: [row, contract.signed_proposal(other, TODAY)]}
        calls = []
        def check(source, venue, today):
            calls.append(venue["id"])
            return other if venue["id"] == "other" else proposal
        for day in (TODAY, TODAY + dt.timedelta(days=1)):
            normalized, plans = contract.prepare(catalogue, ledger, day,
                verify_acceslibre=check, defer_unavailable=True)
            self.assertEqual(contract.apply(normalized, plans), 1)
        self.assertEqual(set(calls), {row["venueId"], "other"})
        self.assertEqual(len(calls), 2)

    def test_fresh_verifier_refuses_unregistered_source_without_download(self):
        catalogue, proposal, row = special_fixture()
        with mock.patch.object(fresh.live.evidence, "registered_venue_source",
                               return_value="https://another.example/"), \
             mock.patch.object(fresh.live, "download", side_effect=AssertionError("network")):
            with self.assertRaises(ValueError):
                fresh.verify(row["officialUrl"], catalogue["venues"][0], TODAY)


if __name__ == "__main__":
    unittest.main()
