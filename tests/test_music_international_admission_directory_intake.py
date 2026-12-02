import copy
import io
import json
from urllib.error import HTTPError
import datetime as dt
import unittest

from scripts import music_international_directory_intake as intake
from scripts import music_international_admission_scheduler as scheduler
from test_music_international_admission_contract import Q, M

TODAY = dt.date(2026, 12, 2)


def bucket(key, q=Q, m=M):
    return {"identityAuthenticated": False, "genreAuthenticated": False,
            "publicationAllowed": False, "concertVerified": False,
            "directoryNameOverlap": True, "identifierConflictOrAlias": False,
            "possibleConcertArtistIds": ["private-id"],
            "observations": [
                {"source": source, "externalId": ident, "normalizedName": key,
                 "identityAuthenticated": False, "genreAuthenticated": False,
                 "publicationAllowed": False, "observedAt": TODAY.isoformat()}
                for source, ident in (("wikidata", q), ("musicbrainz", m))]}


def index(buckets):
    return {"schema": intake.SCHEMA, "publicationAllowed": False,
            "approvalsProposed": 0, "asOf": TODAY.isoformat(), "nameBuckets": buckets}


class DirectoryIntakeTests(unittest.TestCase):
    def test_only_public_ids_and_no_approval(self):
        data = index({"example": bucket("example")})
        before = copy.deepcopy(data)
        hints = intake.hints(data, today=TODAY)
        self.assertEqual(hints, [{"wikidataId": Q, "musicbrainzId": M, "blockedDates": 0}])
        self.assertEqual(data, before)
        state, ticket = scheduler.reserve(scheduler.empty(), hints, now=1796198400)
        self.assertTrue(ticket)
        self.assertEqual(state["admissions"]["artists"], {})

    def test_conflicts_excluded_even_if_flags_are_wrong(self):
        data = index({"example": bucket("example"), "alias": bucket("alias")})
        self.assertEqual(intake.hints(data, today=TODAY), [])
        data = index({"example": bucket("example")})
        data["nameBuckets"]["example"]["identifierConflictOrAlias"] = True
        self.assertEqual(intake.hints(data, today=TODAY), [])

    def test_fixed_private_fetch_and_no_redirect_or_token_leak(self):
        class Response(io.BytesIO):
            status = 200
            headers = {}
            def geturl(self):
                return intake.INDEX_URL
        class Opener:
            def open(self, request, timeout):
                self.request = request
                return Response(json.dumps(index({"example": bucket("example")})).encode())
        opener = Opener()
        result = intake.read_private_index("fixture-token", opener=opener)
        self.assertEqual(len(intake.hints(result, today=TODAY)), 1)
        self.assertEqual(opener.request.full_url, intake.INDEX_URL)
        self.assertEqual(opener.request.get_header("Authorization"), "Bearer fixture-token")
        self.assertIsNone(intake.NoRedirect().redirect_request(None, None, 302, "", {}, "https://other.invalid"))
        class Denied:
            def open(self, request, timeout):
                raise HTTPError(request.full_url, 403, "fixture-token", {}, None)
        with self.assertRaisesRegex(ValueError, "^Private directory index unavailable or invalid$"):
            intake.read_private_index("fixture-token", opener=Denied())

    def test_research_reader_is_fixed_bounded_and_refuses_redirect(self):
        class Response(io.BytesIO):
            status = 200
            headers = {}
            def geturl(self):
                return intake.RESEARCH_URL
        class Opener:
            def __init__(self, response):
                self.response = response
            def open(self, request, timeout):
                self.request = request
                return self.response
        opener = Opener(Response(b'{"research":{}}'))
        self.assertEqual(intake.read_private_research("fixture-token", opener=opener),
                         {"research": {}})
        self.assertEqual(opener.request.full_url, intake.RESEARCH_URL)
        for payload in (b'{"a":1,"a":2}', b'not-json'):
            with self.assertRaises(ValueError):
                intake.read_private_research("fixture-token", opener=Opener(Response(payload)))
        class Redirect(Response):
            def geturl(self):
                return "https://other.invalid"
        with self.assertRaises(ValueError):
            intake.read_private_research("fixture-token", opener=Opener(Redirect(b'{}')))
        with self.assertRaises(ValueError):
            intake._read_private("fixture-token", "https://other.invalid", 100, opener=opener)

    def test_future_and_claimed_authority_rejected(self):
        data = index({"example": bucket("example")})
        for field in ("identityAuthenticated", "publicationAllowed"):
            bad = copy.deepcopy(data)
            bad["nameBuckets"]["example"][field] = True
            with self.assertRaises(ValueError):
                intake.hints(bad, today=TODAY)
        data["asOf"] = "2026-12-03"
        with self.assertRaises(ValueError):
            intake.hints(data, today=TODAY)

    def test_match_snapshot_pins_both_reads_and_rejects_bad_ref(self):
        sha = "a" * 40
        urls = [intake.PRIVATE_MAIN_URL,
                intake.MEMORY_URL.removesuffix("main") + sha,
                intake.RESEARCH_URL.removesuffix("main") + sha]
        class Response(io.BytesIO):
            status = 200
            headers = {}
            def __init__(self, url, payload):
                super().__init__(json.dumps(payload).encode())
                self.url = url
            def geturl(self):
                return self.url
        class Opener:
            def __init__(self, ref):
                self.ref = ref
                self.urls = []
            def open(self, request, timeout):
                url = request.full_url
                self.urls.append(url)
                data = self.ref if url == urls[0] else {"fixture": True}
                return Response(url, data)
        ref = {"ref": "refs/heads/main", "object": {"type": "commit", "sha": sha}}
        opener = Opener(ref)
        self.assertEqual(intake.read_private_match_snapshot("fixture-token", opener=opener),
                         ({"fixture": True}, {"fixture": True}))
        self.assertEqual(opener.urls, urls)
        for bad in ("main", "../other", "a" * 39):
            ref["object"]["sha"] = bad
            opener = Opener(ref)
            with self.assertRaises(ValueError):
                intake.read_private_match_snapshot("fixture-token", opener=opener)
            self.assertEqual(opener.urls, urls[:1])
        with self.assertRaises(ValueError):
            intake._read_private("fixture-token", intake.MEMORY_URL,
                                 intake.MAX_MEMORY_BYTES, opener=opener)


if __name__ == "__main__":
    unittest.main()
