"""Offline planning from real screening fixtures; no network or writes."""
import copy
import datetime as dt
import unittest

from scripts import musicbrainz_batch_selection as selection
from scripts import musicbrainz_genre_screen_snapshot as snapshot
from scripts import music_international_admission_scheduler as scheduler
from scripts import music_private_single_source_registry as single
import test_musicbrainz_batch_genre_screen as fixtures
from test_musicbrainz_artist_dump import M, N

DAY = fixtures.DAY
NOW = int(dt.datetime(2026, 12, 2, 22, tzinfo=dt.timezone.utc).timestamp())
Q, Q2 = "Q15920", "Q99"


class BatchSelectionTests(unittest.TestCase):
    def setUp(self):
        f = fixtures.BatchGenreScreenTests()
        self.leads = [f.lead(), fixtures.row(Q2, [N],
                      labels=["Second Band"], genreHints=["heavy metal music"])]
        self.checkpoint = fixtures.state(*self.leads)
        rows = [f.mb(), f.mb(id=N, name="Second Band", genres=[],
                relations=[{"type":"wikidata", "target-type":"url",
                            "url":{"resource":"https://www.wikidata.org/wiki/"+Q2}}])]
        report = f.run_screen(rows, self.leads)
        pairs = selection.research.hints(self.checkpoint, today=DAY)
        self.memory = snapshot.replace(None, report, today=DAY,
                         input_sha="a"*64, eligible_pairs=pairs)
        self.sha = report["sourceSha256"]
        self.reciprocal = scheduler.empty()
        self.single = single.empty()

    def select(self, **kw):
        return selection.select(self.memory, kw.get("checkpoint", self.checkpoint),
                       self.reciprocal, self.single, now=kw.get("now", NOW),
                       expected_sha=kw.get("sha", self.sha), limit=kw.get("limit", 20))

    def test_priority_limit_and_no_mutation(self):
        before = copy.deepcopy((self.memory,self.checkpoint,self.reciprocal,self.single))
        result = self.select(limit=1)
        self.assertEqual(result,[{"wikidataId":Q2,"musicbrainzId":N}])
        self.assertEqual(len(self.select()),2)
        self.assertEqual(before,(self.memory,self.checkpoint,self.reciprocal,self.single))

    def test_changed_research_conflict_refused(self):
        current = copy.deepcopy(self.checkpoint)
        current["research"]["wikidataCandidates"][Q2]["identifierConflict"] = True
        self.assertEqual(self.select(checkpoint=current),[{"wikidataId":Q,"musicbrainzId":M}])

    def test_revocations_in_both_registries(self):
        self.reciprocal["admissions"]["revokedWikidataIds"] = [Q]
        self.single["revoked"] = ["musicbrainz:"+N]
        self.assertEqual(self.select(),[])

    def test_cooldown_and_global_hold(self):
        key = scheduler.pair_key(Q2,N)
        self.reciprocal["attempts"][key] = {"status":"unconfirmed","retryAt":NOW+1}
        self.assertEqual(self.select(),[{"wikidataId":Q,"musicbrainzId":M}])
        self.reciprocal["nextAllowedAt"] = NOW+1
        self.assertEqual(self.select(),[])

    def test_stale_snapshot_and_wrong_archive_skip(self):
        self.assertEqual(self.select(sha="0"*64),[])
        self.assertEqual(self.select(now=NOW+8*86400),[])
        with self.assertRaises(ValueError):
            self.select(limit=1001)
        with self.assertRaises(ValueError):
            self.select(now=NOW-86400)
