"""Local Git fixtures for persistent shared Wikidata reservations."""
import unittest
from unittest.mock import patch

from scripts import music_wikidata_shared_gate_storage as storage
from scripts import music_wikidata_shared_gate as gate
from test_musicbrainz_match_storage import MatchStorageTests

NOW = 1_798_278_000


class SharedGateStorageTests(unittest.TestCase):
    def setUp(self):
        self.fixture = MatchStorageTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.repo = self.fixture.repo
        self.base = self.fixture.base
        self.target = self.repo / storage.TARGET

    def commit(self):
        self.base = self.fixture.commit()

    def bootstrap(self):
        storage.bootstrap(self.repo, self.base)
        self.commit()

    def reserve(self, lane="batch_qualification", now=NOW, preview=False):
        return storage.reserve(self.repo, self.base, lane, now=now,
                               external_hold_until=0, preview=preview)

    def test_explicit_bootstrap_and_no_reset(self):
        with self.assertRaises(ValueError):
            self.reserve()
        self.bootstrap()
        state, raw = storage.load(self.repo, self.base)
        self.assertEqual(state, gate.empty())
        self.assertTrue(raw)
        with self.assertRaises(ValueError):
            storage.bootstrap(self.repo, self.base)
        self.assertEqual(self.target.read_bytes(), raw)

    def test_preview_is_read_only(self):
        self.bootstrap()
        raw = self.target.read_bytes()
        ticket = self.reserve(preview=True)
        self.assertEqual(ticket["lane"], "batch_qualification")
        self.assertEqual(self.target.read_bytes(), raw)
        self.assertEqual(self.fixture.git("status", "--porcelain"), "")

    def test_committed_reservation_blocks_other_lanes(self):
        self.bootstrap()
        ticket = self.reserve()
        self.assertIsNotNone(ticket)
        # A dirty, locally prepared lease cannot be completed.
        with self.assertRaises(ValueError):
            storage.finish(self.repo, self.base, ticket, now=NOW+1)
        self.commit()
        self.assertIsNone(self.reserve("discovery", NOW+1))
        storage.finish(self.repo, self.base, ticket, now=NOW+5, retry_after=7200)
        self.commit()
        state, _ = storage.load(self.repo, self.base)
        self.assertIsNone(state["reservation"])
        self.assertGreaterEqual(state["nextAllowedAt"], NOW+7205)
        self.assertIsNone(self.reserve("name_research", NOW+7204))

    def test_expired_reservation_recovers_without_replay(self):
        self.bootstrap()
        ticket = self.reserve()
        self.commit()
        self.assertIsNone(self.reserve("discovery", NOW+gate.TTL))
        storage.abandon(self.repo, self.base, now=NOW+gate.TTL)
        self.commit()
        self.assertIsNone(self.reserve("discovery", NOW+gate.TTL))
        with self.assertRaises(ValueError):
            storage.finish(self.repo, self.base, ticket, now=NOW+gate.TTL+1)

    def test_deleted_history_never_bootstraps(self):
        self.bootstrap()
        self.target.unlink()
        self.commit()
        with self.assertRaises(ValueError):
            storage.bootstrap(self.repo, self.base)

    def test_wrong_remote_and_stale_ref_refuse_storage(self):
        self.bootstrap()
        self.fixture.git("remote", "set-url", "origin", "https://example.invalid/repo")
        with self.assertRaises(ValueError):
            self.reserve()
        self.fixture.git("remote", "set-url", "origin",
                         "https://github.com/Sarogal/GrossesOndes.git")
        with self.assertRaises(ValueError):
            storage.load(self.repo, "0"*40)

    def test_only_dedicated_private_path_written(self):
        self.bootstrap()
        source_before = self.fixture.source.read_bytes()
        with patch.object(storage.match, "write_atomic",
                          wraps=storage.match.write_atomic) as writer:
            self.reserve()
        self.assertEqual(writer.call_count, 1)
        self.assertEqual(writer.call_args.args[0], self.target)
        self.assertEqual(self.fixture.source.read_bytes(), source_before)
        self.assertEqual(self.fixture.git("status", "--porcelain"),
                         "M " + storage.TARGET)
