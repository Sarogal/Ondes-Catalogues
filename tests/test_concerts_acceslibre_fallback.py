"""Bounded private fallback only after genuine current geographic rejection."""
import copy
import unittest
from unittest import mock

from automation.concerts import existing_venue_geo_preflight as preflight
from scripts import concert_existing_venue_geo_contract as contract
from test_concerts_acceslibre_publisher_proof import special_fixture, TODAY


def report(vid):
    return {"schema": preflight.evidence.SCHEMA + ".scan",
            "asOf": TODAY.isoformat(), "proposals": [],
            "held": [{"venueId": vid, "geoStage": "registered_geo",
                      "geoDetail": "osm_street_conflict"}],
            "publicationAllowed": False, "publisherAuthorityGranted": False}


class AcceslibreFallbackTests(unittest.TestCase):
    def test_only_fresh_registered_street_hold_creates_research_proposal(self):
        catalogue, proposal, row = special_fixture()
        original = report(row["venueId"])
        before = copy.deepcopy(original)
        with mock.patch.object(preflight.evidence, "registered_venue_source",
                               return_value=row["officialUrl"]):
            verifier = mock.Mock(return_value=proposal)
            extra, diagnostic = preflight.acceslibre_fallback(
                {}, original, catalogue, TODAY, verify=verifier)
        verifier.assert_called_once_with(row["officialUrl"], catalogue["venues"][0], TODAY)
        self.assertEqual(extra["proposals"], [proposal])
        self.assertEqual(diagnostic["status"], "corroborated")
        self.assertEqual(original, before)
        self.assertFalse(extra["publicationAllowed"])

    def test_stale_report_nonstreet_hold_and_signed_same_day_do_not_fetch(self):
        catalogue, proposal, row = special_fixture()
        good = report(row["venueId"])
        wrong = copy.deepcopy(good)
        wrong["held"][0]["geoDetail"] = "osm_name_not_found"
        for previous, research in (({}, wrong), ({}, dict(good, asOf="2026-01-01")),
                                   ({contract.KEY: [row]}, good)):
            with mock.patch.object(preflight.evidence, "registered_venue_source",
                                   return_value=row["officialUrl"]):
                extra, diagnostic = preflight.acceslibre_fallback(
                    previous, research, catalogue, TODAY,
                    verify=lambda *args: self.fail("unexpected fetch"))
                self.assertEqual(extra["proposals"], [])
                self.assertEqual(diagnostic["examined"], 0)

    def test_unavailable_directory_or_wrong_proof_stays_held(self):
        catalogue, proposal, row = special_fixture()
        wrong = dict(proposal)
        del wrong["acceslibreEvidence"]
        for verifier in (lambda *a: wrong,
                         mock.Mock(side_effect=OSError("offline"))):
            with mock.patch.object(preflight.evidence, "registered_venue_source",
                                   return_value=row["officialUrl"]):
                extra, diagnostic = preflight.acceslibre_fallback(
                    {}, report(row["venueId"]), catalogue, TODAY, verify=verifier)
            self.assertEqual(extra["proposals"], [])
            self.assertEqual(diagnostic["status"], "held")


if __name__ == "__main__":
    unittest.main()
