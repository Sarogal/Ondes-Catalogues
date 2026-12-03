"""Offline regression tests for legacy and shared service hold observations."""
import datetime as dt
import unittest

from scripts import music_wikidata_hold_audit as audit
from scripts import music_international_admission_scheduler as scheduler
from scripts import musicbrainz_batch_pilot as batch
from scripts import music_wikidata_shared_gate as gate

NOW = int(dt.datetime(2026, 12, 3, 10, tzinfo=dt.timezone.utc).timestamp())


class HoldAuditTests(unittest.TestCase):
    def setUp(self):
        self.discovery = {"schema": audit.DISCOVERY_SCHEMA,
                          "publicationAllowed": False, "approvalsProposed": 0,
                          "lastAttempt": None, "notBefore": None}
        self.names = {"schema": audit.NAME_SCHEMA, "publicationAllowed": False,
                      "approvalsProposed": 0, "asOf": "2026-12-03",
                      "serviceFailureKind": None, "serviceRetryAfterKey": None}
        self.reciprocal = scheduler.empty()
        self.batch = batch.empty()
        self.shared = gate.empty()

    def assess(self):
        return audit.assess(self.discovery, self.names, self.reciprocal,
                            self.batch, self.shared, now=NOW)

    def test_healthy_diagnostic_never_authorizes_network(self):
        report = self.assess()
        self.assertEqual(report["blockers"], [])
        self.assertFalse(report["networkQualificationAllowed"])
        self.assertFalse(report["eventPublicationAllowed"])

    def test_unknown_legacy_hold_never_assumed_expired(self):
        self.names.update(serviceFailureKind="maxlag", serviceRetryAfterKey="private-name")
        report = self.assess()
        self.assertTrue(report["legacyNameHoldUnresolved"])
        self.assertIn("name_research_unresolved_legacy_hold", report["blockers"])
        self.assertNotIn("private-name", str(report))
        self.assertNotIn("maxlag", str(report))

    def test_missing_durable_states_are_blockers(self):
        self.batch = self.shared = None
        self.assertEqual(self.assess()["blockers"],
                         ["batch_state_not_initialized", "shared_gate_not_initialized"])

    def test_latest_known_hold_and_active_lease(self):
        self.discovery["notBefore"] = dt.datetime.fromtimestamp(
            NOW+400, dt.timezone.utc).isoformat()
        self.shared, _ = gate.reserve(self.shared, "discovery", now=NOW,
                                      external_hold_until=0)
        report = self.assess()
        self.assertEqual(report["nextKnownAllowedAt"], NOW+gate.TTL)
        self.assertIn("shared_gate_reservation", report["blockers"])
        self.assertIn("discovery_cooldown", report["blockers"])

    def test_malformed_metadata_fails_closed(self):
        del self.names["serviceFailureKind"]
        with self.assertRaises(ValueError):
            self.assess()
        self.names["serviceFailureKind"] = "maxlag"
        with self.assertRaises(ValueError):
            self.assess()
        self.names["serviceFailureKind"] = None
        self.discovery["notBefore"] = "2026-12-03T11:00:00"
        with self.assertRaises(ValueError):
            self.assess()

    def test_migrated_name_hold_respects_known_deadline(self):
        self.names.update(serviceFailureKind="maxlag", serviceRetryAfterKey="private-name",
                          serviceHoldObservedAt=NOW-100, serviceNotBefore=NOW+3500)
        report = self.assess()
        self.assertFalse(report["legacyNameHoldUnresolved"])
        self.assertIn("name_research_cooldown", report["blockers"])
        self.assertEqual(report["nextKnownAllowedAt"], NOW+3500)
        self.names.update(serviceHoldObservedAt=NOW-3600, serviceNotBefore=NOW)
        self.assertEqual(self.assess()["blockers"], [])
        self.names["serviceNotBefore"] = NOW-1
        with self.assertRaises(ValueError):
            self.assess()
