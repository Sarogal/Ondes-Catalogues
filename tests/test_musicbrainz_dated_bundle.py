"""Offline authenticated dated bundle tests, with no network or private writes."""
import datetime as dt
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import musicbrainz_dated_bundle as bundle

SNAPSHOT = "20261202-001001"
NOW = int(dt.datetime(2026,12,3,12,tzinfo=dt.timezone.utc).timestamp())
SIGNED = int(dt.datetime(2026,12,2,16,tzinfo=dt.timezone.utc).timestamp())
SHA = "a"*64


class DatedBundleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)/"archive"
        self.keyring = Path(temp.name)/"keyring"
        self.folder.mkdir()
        self.keyring.mkdir()
        self.transfers = []

    def signature(self, epoch=SIGNED):
        date = dt.datetime.fromtimestamp(epoch,dt.timezone.utc).date().isoformat()
        f = bundle.dump.SIGNING_FINGERPRINT
        return subprocess.CompletedProcess([],0,
            f"[GNUPG:] VALIDSIG {f} {date} {epoch} 0 4 0 1 10 00 {f}\n".encode(),b"")

    def transfer(self, folder, name, *, snapshot, observe):
        self.transfers.append((snapshot,name))
        (folder/name).write_bytes((SHA+"  artist.tar.xz\n").encode() if name=="SHA256SUMS" else b"fixture")

    def fetch(self, *, status=None, digest=SHA, snapshot=SNAPSHOT):
        with patch.object(bundle.dated,"discover",return_value=snapshot), \
             patch.object(bundle.transport,"download",side_effect=self.transfer), \
             patch.object(bundle.subprocess,"run",return_value=self.signature() if status is None else status), \
             patch.object(bundle.dump,"digest",return_value=digest):
            return bundle.fetch(self.folder,self.keyring,clock=lambda: NOW)

    def test_selected_snapshot_is_pinned_for_all_transfers(self):
        result = self.fetch()
        self.assertEqual(self.transfers,[(SNAPSHOT,x) for x in ("SHA256SUMS","SHA256SUMS.asc","artist.tar.xz")])
        self.assertEqual(result,{"snapshot":SNAPSHOT,"archiveDate":"2026-12-02",
                                 "sourceSha256":SHA,"archiveAuthenticated":True,
                                 "eventPublicationAllowed":False})

    def test_bad_signature_prevents_large_transfer(self):
        with self.assertRaises(ValueError):
            self.fetch(status=subprocess.CompletedProcess([],1,b"",b""))
        self.assertEqual(len(self.transfers),2)

    def test_old_signature_cannot_be_relabelled_as_fresh(self):
        with self.assertRaises(ValueError):
            self.fetch(status=self.signature(SIGNED-86400))
        self.assertEqual(len(self.transfers),2)

    def test_future_signature_is_refused(self):
        with self.assertRaises(ValueError):
            self.fetch(status=self.signature(NOW+1))
        self.assertEqual(len(self.transfers),2)

    def test_digest_mismatch_refused_after_download(self):
        with self.assertRaises(ValueError):
            self.fetch(digest="0"*64)
        self.assertEqual(len(self.transfers),3)

    def test_missing_stale_future_or_malformed_snapshot_no_transfer(self):
        for snapshot in (None,"20261125-001001","20261204-001001","../20261202-001001"):
            with self.assertRaises(ValueError):
                self.fetch(snapshot=snapshot)
        self.assertEqual(self.transfers,[])
