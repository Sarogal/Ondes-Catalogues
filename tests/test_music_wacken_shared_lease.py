"""Rendered Wacken observations to private Git, via a real local bare remote."""
from contextlib import contextmanager
from datetime import datetime, timezone
import unittest

from scripts import music_wikidata_remote_lease as lease
from scripts import music_wacken_rendered_capture as capture
from scripts import music_wacken_research_storage as storage
from scripts.music_international_admission_client import ServiceHeld
import test_music_wikidata_remote_lease as fixtures
NOW = fixtures.NOW
from test_music_wacken_rendered_capture import Page, snapshot


class WackenLeaseTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.RemoteLeaseTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.repo = self.fixture.repo
        self.git = lease.git_store.git

    def acquire(self, at=NOW, lane="name_research"):
        return lease.acquire(self.repo, lease.remote_head(self.repo), lane,
                             now=at, external_hold_until=0)

    def state(self, at=NOW):
        head = lease.remote_head(self.repo)
        day = datetime.fromtimestamp(at, timezone.utc).date()
        return storage.prior(self.repo, head, today=day)

    def collect(self, receipt, at=NOW, names=("one", "two")):
        reserved = lease.remote_head(self.repo)
        page = Page(result=snapshot(names))
        @contextmanager
        def render(timeout):
            self.assertGreater(timeout, 0)
            self.assertEqual(lease.remote_head(self.repo), reserved)
            self.assertIsNotNone(lease.storage.load(self.repo, reserved)[0]["reservation"])
            yield page
        result = capture.capture_under_lease(receipt, edition=2027,
                     clock=lambda: at+1, render=render)
        self.assertEqual(page.evaluations, 1)
        return result

    def test_create_refresh_and_exact_replay_share_one_atomic_release(self):
        receipt = self.acquire()
        reserved = lease.remote_head(self.repo)
        first = self.collect(receipt)
        self.assertEqual(first, {"wackenCardsObserved": 2, "wackenSnapshotsAdded": 1,
                                 "serviceHeld": False, "sourceAuthenticated": False,
                                 "admissionsAdded": 0, "eventPublicationAllowed": False})
        head = lease.remote_head(self.repo)
        self.assertEqual(set(self.git(self.repo, "diff", "--name-status", reserved, head)
                             .decode().splitlines()),
                         {"M\t" + lease.storage.TARGET, "A\t" + storage.TARGET})
        raw, state = self.state()
        report = next(iter(state["snapshots"].values()))
        self.assertFalse(report["editionVerified"])
        self.assertFalse(report["performanceVerified"])
        self.assertEqual(len(report["rows"]), 2)
        self.assertIsNone(lease.storage.load(self.repo, head)[0]["reservation"])

        at = NOW + lease.gate.COOLDOWN + 1
        receipt = self.acquire(at)
        reserved = lease.remote_head(self.repo)
        self.assertEqual(self.collect(receipt, at)["wackenSnapshotsAdded"], 0)
        head = lease.remote_head(self.repo)
        self.assertEqual(self.git(self.repo, "diff", "--name-only", reserved, head)
                         .decode().splitlines(), [lease.storage.TARGET])
        self.assertEqual(self.state(at)[0], raw)

        at = NOW + 86400
        receipt = self.acquire(at)
        reserved = lease.remote_head(self.repo)
        self.assertEqual(self.collect(receipt, at, ("three",))["wackenSnapshotsAdded"], 1)
        head = lease.remote_head(self.repo)
        self.assertEqual(set(self.git(self.repo, "diff", "--name-status", reserved, head)
                             .decode().splitlines()),
                         {"M\t" + lease.storage.TARGET, "M\t" + storage.TARGET})
        after = self.state(at)[1]["snapshots"]
        self.assertEqual(len(after), 2)
        self.assertTrue(all(after[k] == v for k,v in state["snapshots"].items()))

    def test_hold_preserves_shared_retry_without_creating_memory(self):
        receipt = self.acquire()
        reserved = lease.remote_head(self.repo)
        @contextmanager
        def held(_):
            raise ServiceHeld("wacken", "rate_limit", 7200)
            yield
        result = capture.capture_under_lease(receipt, edition=2027,
                     clock=lambda: NOW+1, render=held)
        self.assertTrue(result["serviceHeld"])
        self.assertEqual(result["wackenSnapshotsAdded"], 0)
        head = lease.remote_head(self.repo)
        self.assertEqual(self.git(self.repo, "diff", "--name-only", reserved, head)
                         .decode().splitlines(), [lease.storage.TARGET])
        self.assertEqual(lease.storage.load(self.repo, head)[0]["nextAllowedAt"], NOW+7201)
        self.assertIsNone(self.state()[0])

    def test_invalid_capture_never_releases_or_writes(self):
        receipt = self.acquire()
        reserved = lease.remote_head(self.repo)
        @contextmanager
        def wrong(_):
            yield Page(result=None)
        with self.assertRaises(ValueError):
            capture.capture_under_lease(receipt, edition=2027,
                        clock=lambda: NOW+1, render=wrong)
        self.assertEqual(lease.remote_head(self.repo), reserved)
        self.assertIsNone(self.state()[0])
        self.assertIsNotNone(lease.storage.load(self.repo, reserved)[0]["reservation"])

    def test_deleted_memory_never_recreated(self):
        self.collect(self.acquire())
        self.git(self.repo, "rm", "--", storage.TARGET)
        self.git(self.repo, "commit", "-m", "Deleted fixture")
        self.git(self.repo, "push", "origin", "main")
        at = NOW + 86400
        receipt = self.acquire(at)
        with self.assertRaises(ValueError):
            receipt.execute(lambda: self.fail("unexpected render"), clock=lambda: at+1,
                            wacken_capture=True)

    def test_incompatible_checkpoint_refused_before_operation(self):
        receipt = self.acquire()
        with self.assertRaises(ValueError):
            receipt.execute(lambda: self.fail("unexpected render"), clock=lambda: NOW+1,
                            booking_report=True, wacken_capture=True)

    def test_wrong_lane_refuses_before_operation(self):
        receipt = self.acquire(lane="discovery")
        with self.assertRaises(ValueError):
            receipt.execute(lambda: self.fail("unexpected render"), clock=lambda: NOW+1,
                            wacken_capture=True)

    def test_capacity_refuses_without_rendering_or_erasing_prior_memory(self):
        from unittest.mock import patch
        self.collect(self.acquire())
        first = self.state()[0]
        at = NOW + 86400
        receipt = self.acquire(at)
        with patch.object(storage.memory, "MAX_SNAPSHOTS", 1):
            with self.assertRaises(ValueError):
                receipt.execute(lambda: self.fail("unexpected render"), clock=lambda: at+1,
                                wacken_capture=True)
        self.assertEqual(self.state(at)[0], first)

    def test_validate_addition_rejects_replaced_history_even_if_shape_valid(self):
        self.collect(self.acquire())
        head = lease.remote_head(self.repo)
        day = datetime.fromtimestamp(NOW+86400, timezone.utc).date()
        _, old = self.state()
        # A valid snapshot by itself does not authorize replacing earlier observations.
        replacement = storage.memory.observe(storage.memory.empty(),
                     source=storage.memory.reader.SOURCE, edition=2027,
                     observed_on=day, today=day, document=snapshot(["new"])["html"].encode())
        self.assertEqual(len(replacement["snapshots"]), len(old["snapshots"]))
        with self.assertRaises(ValueError):
            storage.validate_addition(self.repo, head, lease.git_store.encode(replacement), today=day)
