"""Offline bounded transport -> official roster parser -> discovery contract."""
import unittest
from unittest.mock import patch, Mock

from scripts import music_booking_roster_client as client
from scripts.music_international_admission_client import ServiceHeld
from test_music_booking_roster_html import DAY, Index, card, page


class BookingRosterClientTests(unittest.TestCase):
    def fixture(self, status=200, raw=None, **headers):
        if raw is None:
            raw = page(card()+card(name="Second", slug="second")).encode()
        response = Mock(status=status)
        response.getheader.side_effect = {
            "Content-Type": "text/html; charset=UTF-8", **headers}.get
        response.read.return_value = raw
        connection = Mock()
        connection.getresponse.return_value = response
        return connection, response

    def test_end_to_end_and_single_request(self):
        conn, resp = self.fixture()
        with patch.object(client, "DNSPinnedHTTPSConnection", return_value=conn) as factory:
            reader = client.Client()
            out = reader.collect(today=DAY, name_index=Index())
            self.assertEqual(out["plan"]["distinctProfileUrls"], 2)
            self.assertEqual(out["plan"]["admissionsAdded"], 0)
            self.assertFalse(out["artistIdentityVerified"])
            self.assertFalse(out["eventPublicationAllowed"])
            self.assertEqual(out["profileHints"][0]["genreHintText"], "Black metal")
            with self.assertRaises(ValueError):
                reader.collect(today=DAY, name_index=Index())
        factory.assert_called_once()
        self.assertEqual(factory.call_args.args, ("www.necrofuryagency.com",))
        self.assertEqual(conn.request.call_args.args, ("GET", "/roster.html"))
        conn.request.assert_called_once()
        resp.read.assert_called_once_with(client.MAX_HTML + 1)
        conn.close.assert_called_once()

    def test_status_429_503_and_redirect_never_follow_or_retry(self):
        for status in (301, 302, 429, 503):
            with self.subTest(status=status):
                conn, resp = self.fixture(status, **{"Retry-After": "7200",
                                                    "Location": "https://evil.example/"})
                with patch.object(client, "DNSPinnedHTTPSConnection", return_value=conn):
                    reader = client.Client()
                    with self.assertRaises(ServiceHeld) as caught:
                        reader.collect(today=DAY, name_index=Index())
                    self.assertEqual(caught.exception.status, "http_" + str(status))
                    self.assertEqual(caught.exception.retry_after, 7200)
                    with self.assertRaises(ValueError):
                        reader.collect(today=DAY, name_index=Index())
                resp.read.assert_not_called()
                conn.request.assert_called_once()
                conn.close.assert_called_once()

    def test_bad_payloads_do_not_produce_plan(self):
        fixtures = (
            self.fixture(**{"Content-Type": "application/json"}),
            self.fixture(**{"Content-Encoding": "gzip"}),
            self.fixture(**{"Content-Type": "text/html; charset=latin-1"}),
            self.fixture(**{"Content-Length": str(client.MAX_HTML + 1)}),
            self.fixture(raw=b"x" * (client.MAX_HTML + 1)),
            self.fixture(raw=b"x", **{"Content-Length": "2"}),
            self.fixture(raw=b"\xff"),
            self.fixture(raw=b"<html>not a roster</html>"),
        )
        for conn, _ in fixtures:
            with patch.object(client, "DNSPinnedHTTPSConnection", return_value=conn):
                with self.assertRaises(ServiceHeld):
                    client.Client().collect(today=DAY, name_index=Index())
                conn.close.assert_called_once()

    def test_source_exclusion_and_invalid_context_do_not_connect(self):
        with patch.object(client, "DNSPinnedHTTPSConnection") as factory:
            with self.assertRaises(ValueError):
                client.Client().collect(today="bad", name_index=Index())
            with patch.object(client, "excluded_source", return_value=True):
                with self.assertRaises(ServiceHeld):
                    client.Client().collect(today=DAY, name_index=Index())
            factory.assert_not_called()

    def test_network_failure_is_held_without_retry(self):
        conn, _ = self.fixture()
        conn.getresponse.side_effect = OSError("private exception text")
        with patch.object(client, "DNSPinnedHTTPSConnection", return_value=conn):
            with self.assertRaises(ServiceHeld) as caught:
                client.Client().collect(today=DAY, name_index=Index())
        self.assertEqual(caught.exception.status, "transport_or_encoding_failure")
        conn.request.assert_called_once()
        conn.close.assert_called_once()
