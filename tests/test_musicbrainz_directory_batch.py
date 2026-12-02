"""Offline real tar.xz fixtures for batch reconciliation; no network."""
import datetime as dt
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from scripts import musicbrainz_artist_dump as dump
from scripts import musicbrainz_directory_batch as batch
from test_music_international_admission_directory_intake import bucket, index
from test_musicbrainz_artist_dump import artist, M, N

TODAY = dt.date(2026, 12, 2)


class DirectoryBatchTests(unittest.TestCase):
    def run_batch(self, data, rows):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "artist.tar.xz"
            raw = b"".join(json.dumps(row).encode() + b"\n" for row in rows)
            with tarfile.open(path, "w:xz") as tar:
                info = tarfile.TarInfo("mbdump/artist")
                info.size = len(raw)
                tar.addfile(info, io.BytesIO(raw))
            return batch.reconcile(data, today=TODAY, archive=path,
                                   expected_sha=dump.digest(path))

    def test_one_scan_many_pairs_and_no_private_labels(self):
        data = index({"private-a": bucket("private-a", "Q15920", M),
                      "private-b": bucket("private-b", "Q99", N)})
        result = self.run_batch(data, [artist(), artist(N, "Q99")])
        self.assertEqual(len(result["matchedPairs"]), 2)
        self.assertEqual(result["rowsScanned"], 2)
        self.assertEqual(result["unresolvedPairs"], 0)
        self.assertNotIn("private-", json.dumps(result))
        self.assertNotIn("Example Band", json.dumps(result))
        for key in ("identityAuthenticated", "genreAuthenticated",
                    "eventPublicationAllowed"):
            self.assertFalse(result[key])

    def test_wrong_qid_and_missing_pair_are_not_matches(self):
        data = index({"a": bucket("a", "Q15920", M),
                      "b": bucket("b", "Q99", N)})
        result = self.run_batch(data, [artist(M, "Q123")])
        self.assertEqual(result["matchedPairs"], [])
        self.assertEqual(result["mismatchedPairs"], 1)
        self.assertEqual(result["unresolvedPairs"], 1)

    def test_duplicate_archive_identity_is_unresolved(self):
        result = self.run_batch(index({"a": bucket("a", "Q15920", M)}),
                                [artist(), artist()])
        self.assertEqual(result["matchedPairs"], [])
        self.assertEqual(result["conflictingTargets"], 1)
        self.assertEqual(result["unresolvedPairs"], 1)

    def test_empty_and_oversize_never_scan(self):
        with patch.object(dump, "scan") as scan:
            result = batch.reconcile(index({}), today=TODAY, archive=None,
                                     expected_sha=None)
            self.assertFalse(result["scanned"])
            with patch.object(dump, "MAX_TARGETS", 0):
                with self.assertRaises(ValueError):
                    batch.reconcile(index({"a": bucket("a", "Q15920", M)}),
                                    today=TODAY, archive=None, expected_sha=None)
            scan.assert_not_called()
