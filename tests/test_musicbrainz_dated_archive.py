"""Offline index selection and transport refusal tests."""
import datetime as dt
import io
import unittest
from urllib.error import HTTPError, URLError

from scripts import musicbrainz_dated_archive as dated

TODAY = dt.date(2026, 12, 3)


class Response(io.BytesIO):
    def __init__(self, body, url, *, status=200, media="text/html; charset=utf-8"):
        super().__init__(body)
        self.url = url
        self.status = status
        self.headers = {"Content-Type": media}

    def geturl(self):
        return self.url


class Opener:
    def __init__(self, answers):
        self.answers = iter(answers)
        self.urls = []

    def open(self, request, timeout):
        self.urls.append(request.full_url)
        result = next(self.answers)
        if isinstance(result, Exception):
            raise result
        return result


class DatedArchiveTests(unittest.TestCase):
    def test_select_latest_valid_recent_directory(self):
        raw = b'<a href="20261125-001001/">old</a><a href="20261128-001001/">first</a><a href="20261202-001001/">second</a><a href="20261204-001001/">future</a>'
        self.assertEqual(dated.select(raw,today=TODAY),"20261202-001001")
        self.assertEqual(dated.snapshot_date("20261202-001001"),dt.date(2026,12,2))

    def test_reject_foreign_paths_and_invalid_dates(self):
        raw = b'<a href="https://other.example/20261203-001001/">external</a><a href="../20261203-001001/">parent</a><a href="latest/">alias</a><a href="20261131-001001/">invalid date</a><a href="20261203-999999/">invalid time</a><a href="20261203-001001/?x">query</a><a href="20261203-001001/" href="other">ambiguous</a><a href="20261126-001001/">eligible</a>'
        self.assertEqual(dated.select(raw,today=TODAY),"20261126-001001")
        self.assertIsNone(dated.select(b'<a href="20261125-001001/">expired</a>',today=TODAY))

    def test_index_size_and_invalid_utf8_fail_closed(self):
        for raw in (b"",b"x"*(dated.MAX_INDEX_BYTES+1),b"\xff"):
            with self.assertRaises(ValueError):
                dated.select(raw,today=TODAY)

    def test_discovery_uses_only_fixed_https_index(self):
        url = "https://"+dated.HOSTS[0]+dated.INDEX_PATH
        raw = b'<a href="20261202-001001/">recent</a>'
        opener = Opener([Response(raw,url)])
        self.assertEqual(dated.discover(today=TODAY,opener=opener),"20261202-001001")
        self.assertEqual(opener.urls,[url])

    def test_expired_index_falls_back_to_other_fixed_origin(self):
        first, second = ["https://"+host+dated.INDEX_PATH for host in dated.HOSTS]
        opener = Opener([Response(b'<a href="20261125-001001/">expired</a>',first),
                         Response(b'<a href="20261202-001001/">recent</a>',second)])
        self.assertEqual(dated.discover(today=TODAY,opener=opener),"20261202-001001")
        self.assertEqual(opener.urls,[first,second])

    def test_tls_or_unexpected_response_cannot_trigger_downgrade(self):
        first = "https://"+dated.HOSTS[0]+dated.INDEX_PATH
        for response in (URLError("certificate verification failed"),
                         HTTPError(first,302,"redirect",{},None),
                         Response(b"x","https://other.example/"),
                         Response(b"x",first,media="application/json")):
            opener = Opener([response])
            with self.assertRaises(ValueError):
                dated.discover(today=TODAY,opener=opener)
            self.assertEqual(opener.urls,[first])
