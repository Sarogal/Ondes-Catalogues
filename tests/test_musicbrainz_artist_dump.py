"""Offline fixture checks of the archive format and CC0 projection."""
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest

from scripts import musicbrainz_artist_dump as dump

M = "65f4f0c5-ef9e-490c-aee3-909e7ae6b2ab"
N = "11111111-2222-4333-8444-555555555555"


def artist(mid=M, q="Q15920"):
    return {"id": mid, "name": "Example Band", "type": "Group",
            "relations": [{"type": "wikidata", "target-type": "url",
                           "url": {"resource": "https://www.wikidata.org/wiki/" + q}}],
            "genres": [{"name": "metal", "count": 99}],
            "tags": [{"name": "private-tag"}], "rating": {"value": 5},
            "annotation": "not imported"}


class DumpTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "artist.tar.xz"

    def archive(self, rows, member="mbdump/artist", final_lf=True, truncate=False):
        payload = b"".join(json.dumps(row).encode() + b"\n" for row in rows)
        if not final_lf:
            payload = payload.rstrip(b"\n")
        if truncate:
            payload = payload[:-1]
        with tarfile.open(self.path, "w:xz") as tar:
            info = tarfile.TarInfo(member)
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
        return dump.digest(self.path)

    def test_signed_manifest_pinned_primary_and_unique_artist_digest(self):
        manifest = "a" * 64 + "  artist.tar.xz\n"
        # GnuPG status syntax: signing fingerprint, date, epoch, expiry,
        # version, reserved, public key algorithm, hash, class, primary.
        status = ("[GNUPG:] VALIDSIG " + "1" * 40 +
                  " 2026-11-28 1795860000 0 4 0 1 10 00 " +
                  dump.SIGNING_FINGERPRINT)
        self.assertEqual(dump.signed_manifest_digest(manifest, status), "a" * 64)
        for invalid in ("", status.replace(dump.SIGNING_FINGERPRINT, "2" * 40),
                        status + "\n[GNUPG:] REVKEYSIG 123", status + "\n" + status):
            with self.assertRaises(ValueError):
                dump.signed_manifest_digest(manifest, invalid)
        with self.assertRaises(ValueError):
            dump.signed_manifest_digest(manifest + manifest, status)

    def test_selected_identity_only(self):
        sha = self.archive([artist(), artist(N, "Q99")])
        result = dump.scan(self.path, {M}, sha)
        self.assertEqual(result["rowsScanned"], 2)
        self.assertEqual(result["identities"], [{"musicbrainzId": M,
            "name": "Example Band", "artistType": "Group", "wikidataId": "Q15920"}])
        self.assertFalse(result["identityAuthenticated"])
        self.assertFalse(result["genreAuthenticated"])
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertNotIn("private-tag", json.dumps(result))

    def test_complete_final_record_without_lf(self):
        sha = self.archive([artist(N, "Q99"), artist()], final_lf=False)
        result = dump.scan(self.path, {M}, sha)
        self.assertEqual(result["targetsFound"], 1)
        self.assertTrue(result["finalRecordWithoutNewline"])
        self.assertEqual(len(result["identities"]), 1)

    def test_truncated_last_json_remains_rejected(self):
        sha = self.archive([artist()], final_lf=False, truncate=True)
        with self.assertRaisesRegex(ValueError, "Invalid artist JSON at row 1"):
            dump.scan(self.path, {M}, sha)

    def test_checksum_and_wrong_member_refused(self):
        sha = self.archive([artist()])
        with self.assertRaises(ValueError):
            dump.scan(self.path, {M}, "0" * 64)
        sha = self.archive([artist()], member="../artist")
        with self.assertRaises(ValueError):
            dump.scan(self.path, {M}, sha)

    def test_duplicate_and_shared_qid_refused(self):
        for rows, targets in (([artist(), artist()], {M}),
                              ([artist(), artist(N)], {M, N})):
            sha = self.archive(rows)
            result = dump.scan(self.path, targets, sha)
            self.assertEqual(result["identities"], [])
            self.assertEqual(result["conflictingTargets"], len(targets))

    def test_ambiguous_or_untrusted_link_refused(self):
        row = artist()
        row["relations"].append({"type": "wikidata", "target-type": "url",
                                 "url": {"resource": "https://www.wikidata.org/wiki/Q99"}})
        sha = self.archive([row])
        self.assertEqual(dump.scan(self.path, {M}, sha)["identities"], [])
        row = artist()
        row["relations"][0]["url"]["resource"] = "https://evil.invalid/wiki/Q15920"
        sha = self.archive([row])
        self.assertEqual(dump.scan(self.path, {M}, sha)["identities"], [])


if __name__ == "__main__":
    unittest.main()
