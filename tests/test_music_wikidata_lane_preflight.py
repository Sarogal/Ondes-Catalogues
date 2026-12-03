"""Offline preflight against committed two-repository Git fixtures."""
import json
import unittest
from unittest.mock import patch

from scripts import music_wikidata_lane_preflight as preflight
import test_musicbrainz_match_storage as fixtures
import test_musicbrainz_batch_pilot_storage as pilot

NOW = pilot.NOW


class LanePreflightTests(unittest.TestCase):
    def setUp(self):
        self.private = pilot.BatchPilotStorageTests()
        self.private.setUp()
        self.addCleanup(self.private.doCleanups)
        self.g = self.private.git
        state = json.loads(self.g.source.read_text())
        state.update(notBefore=None, lastAttempt=None)
        self.g.source.write_text(json.dumps(state), encoding="utf-8")
        self.names = self.g.repo / preflight.match.NAME_RESEARCH
        self.names.write_text(json.dumps({
            "schema": preflight.audit.NAME_SCHEMA, "publicationAllowed": False,
            "approvalsProposed": 0, "asOf": "2026-12-02",
            "serviceFailureKind": None, "serviceRetryAfterKey": None
        }), encoding="utf-8")
        self.g.base = self.g.commit()
        self.public = fixtures.MatchStorageTests()
        self.public.setUp()
        self.addCleanup(self.public.doCleanups)
        self.public.git("remote", "set-url", "origin",
                        "https://github.com/Sarogal/Ondes-Catalogues.git")
        path = self.public.repo / preflight.publisher.STATE_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.private.selection.reciprocal), encoding="utf-8")
        self.public.base = self.public.commit()

    def initialize(self):
        preflight.memories.run(self.g.repo, self.g.base, mode="bootstrap")
        self.g.base = self.g.commit()

    def head(self, repo):
        return self.public.base if repo == self.public.repo else self.g.base

    def report(self):
        return preflight.committed_report(self.public.repo, self.public.base,
                                         self.g.repo, self.g.base, now=NOW)

    def test_committed_inputs_only_and_no_authority(self):
        self.initialize()
        with patch.object(preflight.remote, "remote_head", side_effect=self.head):
            report = self.report()
        decision = preflight.decision(report, "discovery", now=NOW)
        self.assertEqual(decision["status"], "would_acquire")
        self.assertEqual(decision["fallback"], "offline_seed_refresh")
        self.assertFalse(decision["networkQualificationAllowed"])
        self.assertEqual(self.g.git("status", "--porcelain"), "")

    def test_uninitialized_states_refused(self):
        with patch.object(preflight.remote, "remote_head", side_effect=self.head):
            with self.assertRaises(ValueError):
                self.report()

    def test_remote_movement_during_preflight_refused(self):
        self.initialize()
        with patch.object(preflight.remote, "remote_head",
                          side_effect=[self.public.base, self.g.base, "0"*40]):
            with self.assertRaises(ValueError):
                self.report()

    def test_legacy_hold_preserves_offline_discovery(self):
        self.initialize()
        names = json.loads(self.names.read_text())
        names.update(serviceFailureKind="maxlag", serviceRetryAfterKey="private-name")
        self.names.write_text(json.dumps(names), encoding="utf-8")
        self.g.base = self.g.commit()
        with patch.object(preflight.remote, "remote_head", side_effect=self.head):
            report = self.report()
        result = preflight.decision(report, "discovery", now=NOW)
        self.assertEqual(result["status"], "held")
        self.assertEqual(result["fallback"], "offline_seed_refresh")
        self.assertNotIn("private-name", str(result))
        self.assertFalse(result["eventPublicationAllowed"])
