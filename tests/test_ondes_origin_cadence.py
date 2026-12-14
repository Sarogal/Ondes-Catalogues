"""Offline atomic coordination tests; no remote store or network is used."""
import concurrent.futures
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "automation" / "common"))
from ondes_origin_cadence import Coordinator, LocalSQLiteStore, origin_key

A = "https://rockfest.fr/programme"
B = "https://otherfest.fr/programme"


class OriginCadenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "cadence.sqlite"
        self.now = 1_000_000
        self.one = Coordinator(LocalSQLiteStore(self.path, clock=lambda: self.now))
        self.two = Coordinator(LocalSQLiteStore(self.path, clock=lambda: self.now))

    def test_two_connections_compete_for_same_origin(self):
        barrier = threading.Barrier(2)
        def reserve(c, url):
            barrier.wait(timeout=5)
            return c.reserve(url, interval_seconds=3, lease_ms=10000)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(reserve, self.one, A)
            f2 = pool.submit(reserve, self.two, "https://rockfest.fr:443/tickets")
            results = [f1.result(timeout=10), f2.result(timeout=10)]
        self.assertCountEqual([r.reason for r in results], ["reserved", "origin_busy"])
        self.assertEqual(sum(r.reservation is not None for r in results), 1)

    def test_unrelated_origins_do_not_wait_for_busy_origin(self):
        self.assertEqual(self.one.reserve(A, interval_seconds=30, lease_ms=10000).reason,
                         "reserved")
        self.assertEqual(self.two.reserve(B, interval_seconds=30, lease_ms=10000).reason,
                         "reserved")
        self.assertEqual(self.two.reserve(A, interval_seconds=0, lease_ms=10000).reason,
                         "origin_busy")

    def test_completion_and_new_instance_preserve_observed_cadence(self):
        first = self.one.reserve(A, interval_seconds=0, lease_ms=10000).reservation
        self.now += 400
        self.assertTrue(self.one.complete(first, observed_interval_seconds=30))
        self.now += 29999
        reopened = Coordinator(LocalSQLiteStore(self.path, clock=lambda: self.now))
        blocked = reopened.reserve(A, interval_seconds=0, lease_ms=10000)
        self.assertEqual(blocked.reason, "cadence_deferred")
        self.assertEqual(blocked.retry_at_ms, self.now + 1)
        self.now += 1
        self.assertEqual(reopened.reserve(A, interval_seconds=0, lease_ms=10000).reason,
                         "reserved")

    def test_expired_reservation_requires_confirmed_stop_before_cooldown(self):
        first = self.one.reserve(A, interval_seconds=5, lease_ms=1000).reservation
        self.now += 1000
        decision = self.two.reserve(A, interval_seconds=10, lease_ms=1000)
        self.assertEqual(decision.reason, "expired_stop_unconfirmed")
        self.assertIsNone(decision.reservation)
        self.now += 10000
        self.assertEqual(self.two.reserve(A, interval_seconds=10, lease_ms=1000).reason,
                         "expired_stop_unconfirmed")
        # Independent origins remain available even if A needs recovery.
        self.assertEqual(self.two.reserve(B, interval_seconds=0, lease_ms=1000).reason,
                         "reserved")
        # Only the previous owner can acknowledge its actual completion.
        self.assertTrue(self.one.complete(first))
        decision = self.two.reserve(A, interval_seconds=10, lease_ms=1000)
        self.assertEqual(decision.reason, "cadence_deferred")
        self.assertEqual(decision.retry_at_ms, self.now + 10000)
        self.now += 10000
        second = self.two.reserve(A, interval_seconds=10, lease_ms=1000).reservation
        self.assertIsNotNone(second)
        self.assertFalse(self.one.complete(first))
        self.assertEqual(self.one.reserve(A, interval_seconds=0, lease_ms=1000).reason,
                         "origin_busy")
        self.assertTrue(self.two.complete(second))

    def test_clock_rollback_never_grants_new_reservation(self):
        first = self.one.reserve(A, interval_seconds=0, lease_ms=1000).reservation
        self.assertTrue(self.one.complete(first))
        self.now -= 1
        self.assertEqual(self.two.reserve(A, interval_seconds=0, lease_ms=1000).reason,
                         "clock_skew")

    def test_origin_identity_and_editorial_exclusion(self):
        self.assertEqual(origin_key(A), origin_key("https://ROCKFEST.fr:443/other"))
        self.assertNotEqual(origin_key(A), origin_key("http://rockfest.fr/"))
        self.assertNotEqual(origin_key(A), origin_key("https://rockfest.fr:8443/"))
        self.assertNotEqual(origin_key(A), origin_key("https://www.rockfest.fr/"))
        for url in ("https://sueurdemetal.com/", "https://www.sueurdemetal.com/",
                    "https://user@rockfest.fr/", "file:///tmp/x"):
            with self.assertRaises(ValueError):
                self.one.reserve(url, interval_seconds=0, lease_ms=1000)

    def test_invalid_inputs_and_corrupt_state_fail_without_grant(self):
        for interval, duration in ((True, 1000), (-1, 1000), (86401, 1000),
                                   (0, 0), (0, 120001)):
            with self.assertRaises(ValueError):
                self.one.reserve(A, interval_seconds=interval, lease_ms=duration)
        with sqlite3.connect(self.path) as conn:
            conn.execute("INSERT INTO cadence VALUES (?, ?)", (origin_key(A), "null"))
        with self.assertRaises(ValueError):
            self.one.reserve(A, interval_seconds=0, lease_ms=1000)

    def test_store_failure_is_not_an_authorization(self):
        class Failed:
            def transact(self, key, transition):
                raise OSError("Unconfirmed transaction")
        with self.assertRaises(OSError):
            Coordinator(Failed()).reserve(A, interval_seconds=0, lease_ms=1000)


if __name__ == "__main__":
    unittest.main()
