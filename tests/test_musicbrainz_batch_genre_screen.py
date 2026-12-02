"""Offline screening tests on small signed-digest tar fixtures."""
import datetime as dt
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest

from scripts import musicbrainz_artist_dump as dump
from scripts import musicbrainz_batch_genre_screen as screen
from test_musicbrainz_artist_dump import artist, M, N
from test_musicbrainz_wikidata_research_batch import row, state

DAY = dt.date(2026, 12, 2)


class BatchGenreScreenTests(unittest.TestCase):
    def run_screen(self, archive_rows, research_rows, today=DAY):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "artist.tar.xz"
            data = b"".join(json.dumps(r).encode() + b"\n" for r in archive_rows)
            with tarfile.open(path, "w:xz") as tar:
                info = tarfile.TarInfo("mbdump/artist")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            return screen.screen(state(*research_rows), today=today, archive=path,
                                 expected_sha=dump.digest(path))

    def lead(self, **kw):
        fields = {"labels": ["Example Band"], "genreHints": ["heavy metal music"]}
        fields.update(kw)
        return row("Q15920", [M], **fields)

    def mb(self, **kw):
        data = artist()
        data["genres"] = [{"name": "heavy metal", "count": 2}]
        data.update(kw)
        return data

    def test_exact_cross_source_genre_alias_and_no_authority(self):
        result = self.run_screen([self.mb()], [self.lead()])
        self.assertEqual(result["privateCandidates"], [
            {"wikidataId": "Q15920", "musicbrainzId": M, "genreQidHints": ["Q38848"]}])
        self.assertEqual(result["outcomes"]["shared_genre"], 1)
        self.assertFalse(result["genreAuthenticated"])
        self.assertFalse(result["identityAuthenticated"])
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertFalse(result["commercialReuseCleared"])
        self.assertNotIn(M, json.dumps(screen.metrics(result)))
        self.assertNotIn("privateCandidates", screen.metrics(result))

    def test_different_genres_in_scope_are_not_agreement(self):
        result = self.run_screen([self.mb(genres=[{"name":"punk rock","count":2}])],
                                 [self.lead()])
        self.assertEqual(result["outcomes"]["no_shared_genre"], 1)

    def test_tags_do_not_supply_missing_genres(self):
        result = self.run_screen([self.mb(genres=[], tags=[{"name":"heavy metal","count":3}])],
                                 [self.lead()])
        self.assertEqual(result["outcomes"]["missing_genres"], 1)
        self.assertEqual(result["privateCandidates"], [])

    def test_negative_or_invalid_genre_and_electronic_conflict(self):
        for genres, reason in (([{"name":"heavy metal","count":0}], "invalid_genres"),
                               ([{"name":"heavy metal","count":True}], "invalid_genres"),
                               ([{"name":"heavy metal","count":1},
                                 {"name":"hardcore techno","count":1}], "electronic_conflict")):
            result = self.run_screen([self.mb(genres=genres)], [self.lead()])
            self.assertEqual(result["outcomes"][reason], 1)
            self.assertFalse(result["privateCandidates"])

    def test_identity_conflict_and_name_mismatch(self):
        result = self.run_screen([self.mb(name="Different Artist")], [self.lead()])
        self.assertEqual(result["outcomes"]["name_mismatch"], 1)
        result = self.run_screen([self.mb(), self.mb()], [self.lead()])
        self.assertEqual(result["matchedPairsCount"], 0)
        self.assertFalse(result["privateCandidates"])

    def test_stale_research_refused(self):
        with self.assertRaises(ValueError):
            self.run_screen([self.mb()], [self.lead()], DAY+dt.timedelta(days=8))
