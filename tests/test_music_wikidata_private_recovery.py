"""Real private Git recovery fixtures: never replay an artist request."""
import unittest
from unittest.mock import patch

from scripts import music_wikidata_private_recovery as recovery
import test_music_wikidata_first_batch_controller as fixtures

NOW = fixtures.NOW


class PrivateRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.FirstBatchControllerTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.base = self.f.base

    def execute(self,now,preview=True):
        return recovery.run(self.f.public,self.f.public_base,self.f.repo,self.base,
                            now=now,preview=preview)

    def reserve_batch(self):
        b = recovery.batch
        with patch.object(b.pilot.dump,"digest",return_value=self.f.sha):
            receipt = b.acquire(self.f.public,self.f.public_base,self.f.repo,self.base,
                          archive=self.f.folder/"artist.tar.xz",archive_date=b.scheduler.day_for(NOW),
                          expected_sha=self.f.sha,clock=lambda:NOW)
        self.assertIsNotNone(receipt)
        self.base = receipt.base
        return receipt

    def test_idle_run_is_read_only_even_when_confirmed(self):
        self.assertEqual(self.execute(NOW,False)["status"],"not_due")
        self.assertEqual(recovery.remote.remote_head(self.f.repo),self.base)

    def test_expired_pair_preview_then_recover_without_replay(self):
        receipt = self.reserve_batch()
        self.assertEqual(self.execute(NOW+3599,False)["status"],"held")
        report = self.execute(NOW+3600)
        self.assertEqual(report["status"],"would_recover")
        self.assertEqual(report["recovery"],"batch_pair")
        self.assertEqual(recovery.remote.remote_head(self.f.repo),self.base)
        with patch.object(recovery.batch.bounded,"run") as process:
            report = self.execute(NOW+3600,False)
            process.assert_not_called()
        self.assertEqual(report["status"],"recovered")
        self.assertTrue(report["reservationCleared"])
        self.assertFalse(report["networkQualificationAllowed"])
        self.assertEqual(report["nextKnownAllowedAt"],NOW+7200)
        self.base = recovery.remote.remote_head(self.f.repo)
        self.assertEqual(self.execute(NOW+3601,False)["status"],"not_due")
        self.assertEqual(recovery.batch.store.load(self.f.repo,self.base)[0]["pilot"]["dailyRequests"],1)
        with patch.object(recovery.batch.bounded,"run") as process:
            with self.assertRaises(ValueError):
                receipt.execute(clock=lambda:NOW+3601)
            process.assert_not_called()

    def test_expired_regular_lease_recovers_only_shared_memory(self):
        receipt = recovery.remote.acquire(self.f.repo,self.base,"discovery",
                                           now=NOW,external_hold_until=0)
        self.assertIsNotNone(receipt)
        head = recovery.remote.remote_head(self.f.repo)
        self.assertNotEqual(head,self.base)
        self.base = head
        report = self.execute(NOW+3600,False)
        self.assertEqual(report["recovery"],"shared_only")
        self.assertTrue(report["reservationCleared"])
        head = recovery.remote.remote_head(self.f.repo)
        self.assertEqual(recovery.batch.git_store.git(self.f.repo,"diff","--name-only",self.base,head).decode().splitlines(),
                         [recovery.preflight.shared.TARGET])

    def test_orphan_batch_lease_is_never_cleared(self):
        receipt = recovery.remote.acquire(self.f.repo,self.base,"batch_qualification",
                                           now=NOW,external_hold_until=0)
        self.assertIsNotNone(receipt)
        head = recovery.remote.remote_head(self.f.repo)
        self.assertNotEqual(head,self.base)
        self.base = head
        self.assertEqual(self.execute(NOW+3600,False)["status"],"held")
        self.assertEqual(recovery.remote.remote_head(self.f.repo),self.base)
