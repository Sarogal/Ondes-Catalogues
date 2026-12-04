"""Read-only rehearsal against two pinned local Git fixtures."""
import datetime as dt
import json
import unittest
from unittest.mock import patch

from scripts import musicbrainz_batch_pilot_preview as preview
from scripts import musicbrainz_batch_pilot_storage as store
import test_musicbrainz_match_storage as git_fixtures
import test_musicbrainz_batch_pilot_storage as pilot_fixtures

NOW = pilot_fixtures.NOW


class BatchPreviewTests(unittest.TestCase):
    def setUp(self):
        self.private = pilot_fixtures.BatchPilotStorageTests()
        self.private.setUp()
        self.addCleanup(self.private.doCleanups)
        private = self.private.git
        state = json.loads(private.source.read_text())
        state.update(notBefore=None, lastAttempt=None)
        private.source.write_text(json.dumps(state), encoding="utf-8")
        self.names = private.repo / preview.match.NAME_RESEARCH
        self.names.write_text(json.dumps({
            "schema": preview.audit.NAME_SCHEMA, "publicationAllowed": False,
            "approvalsProposed": 0, "asOf": "2026-12-02", "entries": {},
            "serviceFailureKind": None, "serviceRetryAfterKey": None
        }), encoding="utf-8")
        self.single = private.repo / preview.memories.SINGLE_TARGET
        self.single.write_text(json.dumps(preview.memories.single.empty()), encoding="utf-8")
        private.base = private.commit()
        self.public = git_fixtures.MatchStorageTests()
        self.public.setUp()
        self.addCleanup(self.public.doCleanups)
        self.public.git("remote", "set-url", "origin",
                        "https://github.com/Sarogal/Ondes-Catalogues.git")
        path = self.public.repo / preview.publisher.STATE_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.private.selection.reciprocal), encoding="utf-8")
        self.public.base = self.public.commit()

    def run_preview(self):
        private = self.private.git
        return preview.run(self.public.repo, self.public.base, private.repo,
                           private.base, now=NOW)

    def test_metrics_only_and_no_writes_or_network(self):
        with patch.object(store, "write") as write, \
                patch.object(store.pilot.batch, "WikidataBatchClient") as network:
            report = self.run_preview()
            write.assert_not_called()
            network.assert_not_called()
        self.assertEqual(report["status"], "would_reserved")
        self.assertEqual(report["candidateCount"], 2)
        self.assertEqual(report["networkHoldBlockers"],
                         ["batch_state_not_initialized", "shared_gate_not_initialized"])
        self.assertFalse(report["archiveAuthenticated"])
        self.assertTrue(report["singleSourceRegistryLoaded"])
        self.assertFalse(report["networkQualificationAllowed"])
        self.assertFalse(report["reservationWritten"])
        self.assertNotIn("Q15920", str(report))
        self.assertFalse(self.private.target.exists())
        self.assertEqual(self.public.git("status", "--porcelain"), "")
        self.assertEqual(self.private.git.git("status", "--porcelain"), "")

    def test_public_service_hold_blocks_preview(self):
        state = self.private.selection.reciprocal
        state["nextAllowedAt"] = NOW+3600
        path = self.public.repo / preview.publisher.STATE_PATH
        path.write_text(json.dumps(state), encoding="utf-8")
        self.public.base = self.public.commit()
        self.assertEqual(self.run_preview()["candidateCount"], 0)

    def test_dirty_private_checkout_rejected(self):
        self.private.git.source.write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.run_preview()

    def test_discovery_cooldown_blocks_preview(self):
        private = self.private.git
        state = json.loads(private.source.read_text())
        state["lastAttempt"] = dt.datetime.fromtimestamp(NOW-60, dt.timezone.utc).isoformat()
        state["notBefore"] = dt.datetime.fromtimestamp(NOW+3600, dt.timezone.utc).isoformat()
        private.source.write_text(json.dumps(state), encoding="utf-8")
        private.base = private.commit()
        result = self.run_preview()
        self.assertTrue(result["discoveryCooldownActive"])
        self.assertEqual(result["candidateCount"], 0)
        self.assertEqual(result["status"], "would_not_due")
        self.assertFalse(self.private.target.exists())

    def test_missing_or_naive_cooldown_refuses_preview(self):
        for state in ({}, {"lastAttempt": None, "notBefore": "2026-12-03T00:00:00"}):
            with self.assertRaises(ValueError):
                preview.discovery_held(state, now=NOW)

    def test_legacy_name_hold_blocks_batch_without_leaking_identity(self):
        names = json.loads(self.names.read_text())
        names.update(serviceFailureKind="maxlag", serviceRetryAfterKey="private-name")
        self.names.write_text(json.dumps(names), encoding="utf-8")
        self.private.git.base = self.private.git.commit()
        result = self.run_preview()
        self.assertEqual(result["candidateCount"], 0)
        self.assertTrue(result["legacyNameHoldUnresolved"])
        self.assertIn("name_research_unresolved_legacy_hold", result["networkHoldBlockers"])
        self.assertNotIn("private-name", str(result))

    def test_shared_committed_hold_blocks_batch(self):
        private = self.private.git
        preview.shared.bootstrap(private.repo, private.base)
        private.base = private.commit()
        preview.shared.reserve(private.repo, private.base, "discovery",
                               now=NOW, external_hold_until=0, preview=False)
        private.base = private.commit()
        result = self.run_preview()
        self.assertEqual(result["candidateCount"], 0)
        self.assertIn("shared_gate_reservation", result["networkHoldBlockers"])
        self.assertIn("shared_gate_cooldown", result["networkHoldBlockers"])
        self.assertNotIn("shared_gate_not_initialized", result["networkHoldBlockers"])
        self.assertFalse(result["networkQualificationAllowed"])

    def test_committed_single_source_revocation_excludes_candidate(self):
        state = preview.memories.single.empty()
        state["revoked"] = ["wikidata:Q99"]
        self.single.write_text(json.dumps(state), encoding="utf-8")
        self.private.git.base = self.private.git.commit()
        result = self.run_preview()
        self.assertEqual(result["candidateCount"], 1)
        self.assertTrue(result["singleSourceRegistryLoaded"])
        self.assertNotIn("Q99", str(result))

    def test_missing_single_source_registry_refuses_preview(self):
        self.single.unlink()
        self.private.git.base = self.private.git.commit()
        with self.assertRaises(ValueError):
            self.run_preview()

    def test_malformed_committed_single_source_registry_refuses_preview(self):
        state = preview.memories.single.empty()
        state["eventPublicationAllowed"] = True
        self.single.write_text(json.dumps(state), encoding="utf-8")
        self.private.git.base = self.private.git.commit()
        with self.assertRaises(ValueError):
            self.run_preview()
