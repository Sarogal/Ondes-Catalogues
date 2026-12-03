"""Read-only rehearsal against two pinned local Git fixtures."""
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
        self.assertFalse(report["archiveAuthenticated"])
        self.assertFalse(report["singleSourceRegistryAuthenticated"])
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
