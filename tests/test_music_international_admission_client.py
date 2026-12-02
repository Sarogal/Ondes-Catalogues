"""Offline tests of the independent fixed-origin directory client."""
import copy
import io
import json
import unittest
from urllib.error import HTTPError

from scripts import music_international_admission_client as client
from scripts.concerts_cloud_sync import generic_publisher_genre_attested

from test_music_international_admission_contract import WD, MB, Q, M


class Response(io.BytesIO):
    status = 200

    def __init__(self, url, data, headers=None):
        super().__init__(data if isinstance(data, bytes) else json.dumps(data).encode())
        self.url = url
        self.headers = headers if headers is not None else {"Content-Type": "application/json"}

    def geturl(self):
        return self.url


class Opener:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.requests = []

    def open(self, request, timeout):
        self.requests.append((request, timeout))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        if callable(response):
            return response(request.full_url)
        return Response(request.full_url, response)


class IndependentClientTests(unittest.TestCase):
    def verify(self, opener, **changes):
        kwargs = dict(qid=Q, mbid=M, genre_attested=generic_publisher_genre_attested)
        kwargs.update(changes)
        return client.Client(opener).verify_pair(**kwargs)

    def test_only_fixed_public_ids_transmitted_and_no_event_authority(self):
        opener = Opener([{"entities": {Q: WD}}, MB])
        result = self.verify(opener)
        requests = [r for r, _ in opener.requests]
        self.assertEqual(requests[0].full_url, client.WD + Q + ".json")
        self.assertEqual(requests[1].full_url,
                         client.MB + M + "?inc=url-rels%2Bgenres&fmt=json")
        for r in requests:
            self.assertEqual(r.get_method(), "GET")
            self.assertIsNone(r.data)
            self.assertIsNone(r.get_header("Authorization"))
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertTrue(result["requiresEditorialAdmission"])

    def test_invalid_identifier_and_first_direction_stop_before_next_request(self):
        opener = Opener([])
        with self.assertRaises(ValueError):
            self.verify(opener, qid="https://example.invalid/")
        self.assertEqual(opener.requests, [])
        wd = copy.deepcopy(WD)
        wd["claims"].pop("P434")
        opener = Opener([{"entities": {Q: wd}}])
        with self.assertRaises(ValueError):
            self.verify(opener)
        self.assertEqual(len(opener.requests), 1)

    def test_rate_limit_stops_pair_and_respects_retry_after(self):
        opener = Opener([HTTPError(client.WD, 429, "limited",
                                  {"Retry-After": "7200"}, None)])
        with self.assertRaises(client.ServiceHeld) as caught:
            self.verify(opener)
        self.assertEqual(caught.exception.retry_after, 7200)
        self.assertEqual(caught.exception.status, "http_429")
        self.assertEqual(len(opener.requests), 1)

    def test_rejects_redirect_wrong_media_encoding_and_duplicate_keys(self):
        for response in (
            lambda url: Response("https://example.invalid/", {}),
            lambda url: Response(url, {}, {"Content-Type": "text/html"}),
            lambda url: Response(url, {}, {"Content-Type": "application/json",
                                           "Content-Encoding": "gzip"}),
            b'{"entities":{},"entities":{}}',
            b" " * (client.MAX_BYTES + 1),
        ):
            with self.subTest(response=type(response).__name__):
                opener = Opener([response])
                with self.assertRaises(client.ServiceHeld):
                    self.verify(opener)
                self.assertEqual(len(opener.requests), 1)

    def test_client_cannot_reuse_same_pair_or_make_second_pair(self):
        opener = Opener([{"entities": {Q: WD}}, MB])
        transport = client.Client(opener)
        transport.verify_pair(Q, M, genre_attested=generic_publisher_genre_attested)
        with self.assertRaises(ValueError):
            transport.verify_pair(Q, M, genre_attested=generic_publisher_genre_attested)
        self.assertEqual(len(opener.requests), 2)


if __name__ == "__main__":
    unittest.main()
