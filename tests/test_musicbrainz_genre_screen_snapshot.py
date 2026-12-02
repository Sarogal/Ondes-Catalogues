"""Offline snapshot validation using the actual archive screen."""
import copy
import datetime as dt
import unittest

from scripts import musicbrainz_genre_screen_snapshot as snapshot
from scripts import musicbrainz_batch_genre_screen as screen
from test_musicbrainz_batch_genre_screen import BatchGenreScreenTests, DAY
from test_musicbrainz_artist_dump import M, N


class GenreScreenSnapshotTests(unittest.TestCase):
    def setUp(self):
        fixture = BatchGenreScreenTests()
        self.report = fixture.run_screen([fixture.mb()], [fixture.lead()])
        self.pairs = [{"wikidataId":"Q15920", "musicbrainzId":M, "blockedDates":0}]

    def replace(self, prior=None, report=None, **kw):
        return snapshot.replace(prior, self.report if report is None else report,
            today=kw.get("today", DAY), input_sha=kw.get("input_sha", "a"*64),
            eligible_pairs=kw.get("pairs", self.pairs))

    def test_roundtrip_idempotent_and_private_metrics(self):
        state = self.replace()
        snapshot.validate(state)
        self.assertEqual(self.replace(state), state)
        self.assertEqual(snapshot.metrics(state)["screenedCandidates"], 1)
        self.assertNotIn(M, str(snapshot.metrics(state)))
        self.assertNotIn("genreEvidenceBySource", str(snapshot.metrics(state)))
        self.assertFalse(snapshot.metrics(state)["eventPublicationAllowed"])

    def test_inconsistent_counters_and_provenance_refused(self):
        for mutate in (
            lambda r: r["outcomes"].update(shared_genre=0),
            lambda r: r["privateCandidates"][0].update(genreConfidence="wikidata_only"),
            lambda r: r["privateCandidates"][0].update(genreQidHints=["Q3071"]),
            lambda r: r.update(commercialReuseCleared=True),
            lambda r: r.update(genreAuthenticated=True),
            lambda r: r["genreEvidenceLicenses"].update({"musicbrainz:genre-associations":"CC0-1.0"}),
        ):
            bad = copy.deepcopy(self.report)
            mutate(bad)
            with self.assertRaises(ValueError):
                self.replace(report=bad)

    def test_unrelated_pair_and_future_observation_refused(self):
        with self.assertRaises(ValueError):
            self.replace(pairs=[{"wikidataId":"Q15920", "musicbrainzId":N}])
        with self.assertRaises(ValueError):
            self.replace(today=DAY-dt.timedelta(days=1))

    def test_stale_report_and_same_input_conflict_refused(self):
        prior = self.replace()
        bad = copy.deepcopy(self.report)
        bad["observedOn"] = "2026-12-01"
        bad["researchAsOf"] = "2026-12-01"
        with self.assertRaises(ValueError):
            self.replace(prior, bad, today=DAY-dt.timedelta(days=1))
        bad = copy.deepcopy(self.report)
        bad["outcomes"]["shared_genre"] = 0
        bad["outcomes"]["other_genre_review"] = 1
        bad["privateCandidates"] = []
        with self.assertRaises(ValueError):
            self.replace(prior, bad)

    def test_new_complete_snapshot_may_remove_old_lead_not_admission(self):
        prior = self.replace()
        bad = copy.deepcopy(self.report)
        bad["observedOn"] = "2026-12-03"
        bad["outcomes"]["shared_genre"] = 0
        bad["outcomes"]["other_genre_review"] = 1
        bad["privateCandidates"] = []
        updated = self.replace(prior, bad, today=DAY+dt.timedelta(days=1))
        self.assertEqual(snapshot.metrics(updated)["screenedCandidates"], 0)
        self.assertEqual(snapshot.metrics(prior)["screenedCandidates"], 1)
