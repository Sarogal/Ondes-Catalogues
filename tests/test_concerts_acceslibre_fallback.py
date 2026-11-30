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

    def test_event_backed_address_hold_can_trigger_fresh_registered_research(self):
        catalogue, proposal, row = special_fixture()
        catalogue["events"] = [{"venueId": row["venueId"], "status": "confirmed",
                                "sourceType": "salle", "date": TODAY.isoformat(),
                                "officialUrl": row["officialUrl"]}]
        held = report(row["venueId"])
        held["held"] = [{"venueId": row["venueId"], "reason": "no_verified_address",
                         "reasonCounts": {"event_identity_or_address_unconfirmed": 1}}]
        with mock.patch.object(preflight.evidence, "registered_venue_source",
                               return_value=row["officialUrl"]):
            extra, diagnostic = preflight.acceslibre_fallback(
                {}, held, catalogue, TODAY, verify=mock.Mock(return_value=proposal))
        self.assertEqual(extra["proposals"], [proposal])
        self.assertEqual(diagnostic["trigger"], "event_backed_address_hold")
        self.assertEqual(diagnostic["examined"], 1)
        self.assertEqual(diagnostic["eventBackedHolds"], 1)
        for event in (dict(catalogue["events"][0], status="announced"),
                      dict(catalogue["events"][0], date="2000-01-01"),
                      dict(catalogue["events"][0], sourceType="media"),
                      dict(catalogue["events"][0], officialUrl="http://example.org")):
            with mock.patch.object(preflight.evidence, "registered_venue_source",
                                   return_value=row["officialUrl"]):
                extra, diagnostic = preflight.acceslibre_fallback(
                    {}, held, dict(catalogue, events=[event]), TODAY,
                    verify=lambda *a: self.fail("unexpected fetch"))
            self.assertEqual(extra["proposals"], [])
            self.assertEqual(diagnostic["examined"], 0)

    def test_observed_street_conflict_keeps_priority_over_event_hold(self):
        catalogue, proposal, row = special_fixture()
        another = dict(catalogue["venues"][0], id="another")
        catalogue["venues"].append(another)
        catalogue["events"] = [{"venueId": "another", "status": "confirmed",
                                "sourceType": "salle", "date": TODAY.isoformat(),
                                "officialUrl": row["officialUrl"]}]
        held = report(row["venueId"])
        held["held"].append({"venueId": "another", "reason": "no_verified_address",
                             "reasonCounts": {"event_fetch_unavailable": 1}})
        verifier = mock.Mock(return_value=proposal)
        with mock.patch.object(preflight.evidence, "registered_venue_source",
                               return_value=row["officialUrl"]):
            extra, diagnostic = preflight.acceslibre_fallback(
                {}, held, catalogue, TODAY, verify=verifier)
        verifier.assert_called_once_with(row["officialUrl"], catalogue["venues"][0], TODAY)
        self.assertEqual(diagnostic["eligible"], 2)
        self.assertEqual(diagnostic["trigger"], "registered_street_conflict")
        self.assertEqual(extra["proposals"], [proposal])

    def test_isolated_cli_never_runs_after_validated_or_stale_ordinary_report(self):
        import json
        import sys
        from pathlib import Path
        from tempfile import TemporaryDirectory
        catalogue, proposal, row = special_fixture()
        today = preflight.dt.datetime.now(preflight.ZoneInfo("Europe/Paris")).date()
        with TemporaryDirectory() as folder:
            root = Path(folder)
            paths = {name: root / (name + ".json") for name in
                     ("before", "reference", "catalogue", "report")}
            for name in ("reference", "catalogue"):
                paths[name].write_text(json.dumps(catalogue), encoding="utf-8")
            paths["before"].write_text(json.dumps({"schema": preflight.sync.SCHEMA,
                "approvals": []}), encoding="utf-8")
            argv = ["preflight", "--slot", "0", "--acceslibre-only", "--apply"]
            for name, path in paths.items():
                argv.extend(["--" + name, str(path)])
            for as_of, validated in ((today.isoformat(), True), ("2000-01-01", False)):
                saved = {"research": dict(report(row["venueId"]), asOf=as_of),
                         "preflight": {"validatedByPublisher": validated, "applied": False}}
                paths["report"].write_text(json.dumps(saved), encoding="utf-8")
                with mock.patch.object(sys, "argv", argv), \
                     mock.patch.object(preflight, "acceslibre_fallback", side_effect=AssertionError("unexpected fallback")), \
                     mock.patch.object(preflight.evidence, "scan", side_effect=AssertionError("unexpected ordinary scan")), \
                     mock.patch.object(preflight, "atomic_store", side_effect=AssertionError("unexpected write")):
                    preflight.main()
                self.assertEqual(json.loads(paths["report"].read_text()), saved)


if __name__ == "__main__":
    unittest.main()
