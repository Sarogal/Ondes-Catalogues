"""Offline transport fallback tests; never fetch the real archive."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts import musicbrainz_official_download as download


class OfficialDownloadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.calls = []

    def transport(self, responses):
        outcomes = iter(responses)
        def run(argv, **kwargs):
            self.calls.append(argv)
            code, status, content = next(outcomes)
            Path(argv[argv.index("--output")+1]).write_bytes(content)
            return subprocess.CompletedProcess(argv, code, status.encode(), b"")
        return run

    def test_primary_uses_fixed_https_origin(self):
        host = download.download(self.root, "SHA256SUMS",
                      run=self.transport([(0,"200",b"manifest")]))
        self.assertEqual(host, download.HOSTS[0])
        self.assertEqual((self.root/"SHA256SUMS").read_bytes(), b"manifest")
        self.assertEqual(self.calls[0][-1],
            "https://data.metabrainz.org/pub/musicbrainz/data/json-dumps/20261128-001001/SHA256SUMS")
        self.assertNotIn("--location", self.calls[0])
        self.assertEqual(self.calls[0][1], "--disable")

    def test_connection_failure_falls_back_and_discards_partial(self):
        host = download.download(self.root, "artist.tar.xz",
                       run=self.transport([(7,"000",b"partial"),(0,"200",b"complete")]))
        self.assertEqual(host, download.HOSTS[1])
        self.assertEqual((self.root/"artist.tar.xz").read_bytes(), b"complete")
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(len(list(self.root.iterdir())), 1)

    def test_transient_http_error_can_fall_back(self):
        self.assertEqual(download.download(self.root, "SHA256SUMS.asc",
                         run=self.transport([(22,"503",b""),(0,"200",b"signature")])),
                         download.HOSTS[1])

    def test_both_origins_unavailable_leave_no_file(self):
        with self.assertRaises(ValueError):
            download.download(self.root, "artist.tar.xz",
                       run=self.transport([(7,"000",b"x"),(28,"000",b"y")]))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_tls_failure_and_redirect_are_not_accepted(self):
        for code, status in ((60,"000"),(0,"302")):
            self.calls.clear()
            with self.assertRaises(ValueError):
                download.download(self.root, "SHA256SUMS",
                           run=self.transport([(code,status,b"x")]))
            self.assertEqual(len(self.calls), 1)
            self.assertEqual(list(self.root.iterdir()), [])

    def test_empty_oversized_and_foreign_paths_refused(self):
        for payload in (b"",b"x"*100001):
            with self.assertRaises(ValueError):
                download.download(self.root, "SHA256SUMS",
                           run=self.transport([(0,"200",payload)]))
        with self.assertRaises(ValueError):
            download.download(self.root, "../foreign", run=self.transport([]))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_diagnostics_report_each_host_and_status_only(self):
        rows = []
        with self.assertRaises(ValueError):
            download.download(self.root, "SHA256SUMS",
                run=self.transport([(7,"000",b"x"),(22,"503",b"y")]), observe=rows.append)
        self.assertEqual(rows, [
            {"file":"SHA256SUMS", "host":download.HOSTS[0], "curlCode":7,"httpStatus":"000"},
            {"file":"SHA256SUMS", "host":download.HOSTS[1], "curlCode":22,"httpStatus":"503"}])

    def test_untrusted_diagnostic_output_is_not_emitted(self):
        rows = []
        with self.assertRaises(ValueError):
            download.download(self.root, "SHA256SUMS",
                run=self.transport([(0,"unexpected response\nprivate",b"x")]),
                observe=rows.append)
        self.assertEqual(rows[0]["httpStatus"],"invalid")
        self.assertEqual(len(rows),1)

    def test_explicit_dated_snapshot_uses_fixed_origin(self):
        download.download(self.root,"SHA256SUMS",snapshot="20261202-001001",
                          run=self.transport([(0,"200",b"manifest")]))
        self.assertEqual(self.calls[0][-1],
            "https://data.metabrainz.org/pub/musicbrainz/data/json-dumps/20261202-001001/SHA256SUMS")

    def test_untrusted_snapshot_paths_and_invalid_dates_refused(self):
        for snapshot in ("latest","../20261202-001001","https://example.com/","20261131-001001","20261202-999999"):
            with self.assertRaises(ValueError):
                download.download(self.root,"SHA256SUMS",snapshot=snapshot,run=self.transport([]))
        self.assertEqual(self.calls,[])
        self.assertEqual(list(self.root.iterdir()),[])
