import copy
import datetime as dt
import unittest

from scripts import musicbrainz_match_history as history
from scripts import musicbrainz_directory_batch as batch
from test_musicbrainz_artist_dump import M, N

DAY = dt.date(2026, 12, 2)
HASH = "a" * 64
INPUT = "b" * 64


def report(*pairs):
    return {"schema": batch.SCHEMA, "scanned": True, "sourceSha256": HASH,
            "rowsScanned": 100, "candidatePairs": 2, "targetsFound": 2,
            "conflictingTargets": 0, "mismatchedPairs": 0,
            "unresolvedPairs": 2 - len(pairs),
            "matchedPairs": [{"wikidataId": q, "musicbrainzId": m, "blockedDates": 0}
                             for q, m in pairs],
            "identityAuthenticated": False, "genreAuthenticated": False,
            "eventPublicationAllowed": False}


class MatchHistoryTests(unittest.TestCase):
    def test_repeat_is_idempotent_and_prior_is_unchanged(self):
        old = history.empty()
        result = history.incorporate(old, report(("Q1", M)), today=DAY, input_sha=INPUT)
        self.assertEqual(old, history.empty())
        self.assertEqual(result, history.incorporate(result, report(("Q1", M)),
                                                     today=DAY, input_sha=INPUT))
        self.assertFalse(result["identityAuthenticated"])
        self.assertFalse(result["eventPublicationAllowed"])

    def test_new_snapshot_preserves_history_but_not_current_authority(self):
        first = history.incorporate(history.empty(), report(("Q1", M), ("Q2", N)),
                                    today=DAY, input_sha=INPUT)
        second = history.incorporate(first, report(("Q2", N)),
                                     today=DAY + dt.timedelta(days=1), input_sha="c" * 64)
        self.assertEqual(len(second["history"]), 2)
        self.assertEqual(second["latest"]["matchedKeys"], ["Q2:" + N])
        self.assertEqual(second["history"]["Q1:" + M]["lastObserved"], DAY.isoformat())
        self.assertEqual(second["history"]["Q2:" + N]["firstObserved"], DAY.isoformat())

    def test_bad_report_cannot_mutate_state(self):
        prior = history.incorporate(history.empty(), report(("Q1", M)), today=DAY, input_sha=INPUT)
        before = copy.deepcopy(prior)
        for bad in (dict(report(), scanned=False), dict(report(), genreAuthenticated=True),
                    dict(report(), unresolvedPairs=1), dict(report(), sourceSha256="bad"),
                    report(("Q1", M), ("Q1", N)), report(("Q1", M), ("Q2", M))):
            with self.assertRaises(ValueError):
                history.incorporate(prior, bad, today=DAY, input_sha=INPUT)
        with self.assertRaises(ValueError):
            history.incorporate(prior, report(("Q2", N)), today=DAY, input_sha=INPUT)
        with self.assertRaises(ValueError):
            history.incorporate(prior, report(), today=DAY-dt.timedelta(days=1), input_sha=INPUT)
        self.assertEqual(prior, before)

    def test_invalid_prior_and_unscanned_zero_input_refused(self):
        prior = history.empty()
        prior["history"]["Q1:" + M] = {}
        with self.assertRaises(ValueError):
            history.incorporate(prior, report(), today=DAY, input_sha=INPUT)
        with self.assertRaises(ValueError):
            history.incorporate(history.empty(), dict(report(), scanned=False, candidatePairs=0),
                                today=DAY, input_sha=INPUT)
