"""Archive coverage fixtures: only final matching identities count."""
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest

from scripts import musicbrainz_artist_dump as dump
from scripts import musicbrainz_genre_probe as probe
from test_musicbrainz_artist_dump import artist, M, N


class GenreProbeTests(unittest.TestCase):
    def run_probe(self, rows, pairs):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "artist.tar.xz"
            data = b"".join(json.dumps(row).encode() + b"\n" for row in rows)
            with tarfile.open(path, "w:xz") as tar:
                info = tarfile.TarInfo("mbdump/artist")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            return probe.probe([{"wikidataId": q, "musicbrainzId": m} for q, m in pairs],
                               archive=path, expected_sha=dump.digest(path))

    def test_genres_and_tags_separate_and_no_raw_labels(self):
        row = artist()
        row["genres"] = [{"name": "death metal", "count": 2}]
        row["tags"] = [{"name": "private-tag", "count": 5}]
        result = self.run_probe([row], [("Q15920", M)])
        self.assertEqual(result["matchedPairsCount"], 1)
        self.assertEqual(result["coverage"]["genres"]["reviewedTaxonomyOverlap"], 1)
        self.assertEqual(result["coverage"]["tags"]["reviewedTaxonomyOverlap"], 0)
        self.assertEqual(result["genreEvidenceLicense"], "CC-BY-NC-SA-3.0")
        self.assertFalse(result["commercialReuseCleared"])
        self.assertFalse(result["genreAuthenticated"])
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertNotIn("private-tag", json.dumps(result))
        self.assertNotIn(M, json.dumps(result))

    def test_no_genre_inference_from_tags(self):
        row = artist()
        del row["genres"]
        row["tags"] = [{"name": "death metal", "count": 2}]
        result = self.run_probe([row], [("Q15920", M)])
        self.assertEqual(result["coverage"]["genres"]["absent"], 1)
        self.assertEqual(result["coverage"]["genres"]["reviewedTaxonomyOverlap"], 0)
        self.assertEqual(result["coverage"]["tags"]["reviewedTaxonomyOverlap"], 1)

    def test_conflicts_and_mismatch_not_counted(self):
        row = artist()
        other = artist(N, "Q99")
        result = self.run_probe([row, row, other], [("Q15920", M), ("Q98", N)])
        self.assertEqual(result["matchedPairsCount"], 0)
        self.assertTrue(all(v == 0 for group in result["coverage"].values()
                            for v in group.values()))

    def test_invalid_empty_and_nonpositive_fields(self):
        for value, expected in (([], "empty"), ("bad", "invalid"),
                                ([{"name": "death metal", "count": True}], "invalid"),
                                ([{"name": "death metal", "count": 0}], "noPositive")):
            row = artist()
            row["genres"] = value
            result = self.run_probe([row], [("Q15920", M)])
            self.assertEqual(result["coverage"]["genres"][expected], 1)
            self.assertEqual(result["coverage"]["genres"]["reviewedTaxonomyOverlap"], 0)
