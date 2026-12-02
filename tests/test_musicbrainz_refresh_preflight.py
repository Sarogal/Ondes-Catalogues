"""Read-only preflight tests, including a real private Git fixture."""
import copy
import datetime as dt
import unittest

from scripts import musicbrainz_refresh_preflight as preflight
from scripts import musicbrainz_match_history as history
from test_musicbrainz_match_history import report, INPUT
from test_musicbrainz_artist_dump import M, N
from test_musicbrainz_wikidata_research_batch import row, state
import test_musicbrainz_match_storage as fixture

DAY = dt.date(2026, 12, 2)


class RefreshPlanTests(unittest.TestCase):
    def setUp(self):
        self.memory = history.incorporate(history.empty(), report(("Q1", M)),
                                          today=DAY, input_sha=INPUT)
        self.checkpoint = state(row("Q1", [M]), row("Q2", [N]))
        self.sha = self.memory["latest"]["sourceSha256"]

    def plan(self, **kw):
        args = dict(input_sha=INPUT, archive_sha=self.sha, today=DAY)
        args.update(kw)
        return preflight.plan(self.memory, self.checkpoint, **args)

    def test_unchanged_inputs_do_not_refresh_or_change_state(self):
        before = copy.deepcopy((self.memory, self.checkpoint))
        result = self.plan()
        self.assertFalse(result["refreshNeeded"])
        self.assertEqual(result["reason"], "unchanged_inputs")
        self.assertEqual((self.memory, self.checkpoint), before)
        self.assertFalse(result["historyWritten"])

    def test_new_archive_or_checkpoint_needs_scan(self):
        self.assertTrue(self.plan(archive_sha="f"*64)["refreshNeeded"])
        self.assertTrue(self.plan(input_sha="e"*64)["refreshNeeded"])

    def test_old_unchanged_observations_not_artificially_renewed(self):
        result = self.plan(today=DAY+dt.timedelta(days=8))
        self.assertTrue(result["observationStale"])
        self.assertFalse(result["refreshNeeded"])
        self.assertEqual(result["reason"], "research_stale")

    def test_empty_candidates_never_erase_history(self):
        self.checkpoint = state(row("Q1", []))
        result = self.plan(input_sha="e"*64)
        self.assertEqual(result["reason"], "no_eligible_candidates")
        self.assertFalse(result["refreshNeeded"])
        self.assertEqual(result["historicalPairs"], 1)

    def test_missing_memory_and_future_observation_refused(self):
        with self.assertRaises(ValueError):
            self.plan(today=DAY-dt.timedelta(days=1))
        self.memory = history.empty()
        with self.assertRaises(ValueError):
            self.plan()


class GitPreflightTests(unittest.TestCase):
    setUp = fixture.MatchStorageTests.setUp
    git = fixture.MatchStorageTests.git
    commit = fixture.MatchStorageTests.commit
    run_storage = fixture.MatchStorageTests.run_storage

    def test_committed_history_read_without_archive_or_write(self):
        with self.assertRaises(ValueError):
            preflight.inspect(self.repo, self.base, self.sha, today=DAY)
        self.run_storage("bootstrap")
        self.base = self.commit()
        original = self.target.read_bytes()
        self.archive.unlink()
        result = preflight.inspect(self.repo, self.base, self.sha, today=DAY)
        self.assertEqual(result["reason"], "unchanged_inputs")
        self.assertEqual(self.target.read_bytes(), original)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertTrue(preflight.inspect(self.repo, self.base, "e"*64,
                                          today=DAY)["refreshNeeded"])
