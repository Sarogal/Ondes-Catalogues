"""Offline fixed-origin batch retrieval and real signed-digest tar fixtures."""
import copy
import datetime as dt
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from scripts import musicbrainz_batch_qualification as batch
from scripts import music_international_admission_client as client
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre
from test_music_international_admission_client import Opener
from test_music_international_admission_contract import WD, MB, Q, M, external
import test_musicbrainz_artist_dump as fixtures

DAY = dt.date(2026, 12, 2)
Q2 = "Q98765"
M2 = fixtures.N


class BatchQualificationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.DumpTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        wd2, mb2 = copy.deepcopy((WD, MB))
        wd2["id"] = Q2
        wd2["claims"]["P434"] = [external(M2)]
        wd2["labels"]["en"]["value"] = "Second Band"
        mb2["id"] = M2
        mb2["name"] = "Second Band"
        mb2["relations"][0]["url"]["resource"] = batch.contract.WIKIDATA + Q2
        mb2["genres"] = []
        self.rows = [copy.deepcopy(MB), mb2]
        self.entities = {Q: copy.deepcopy(WD), Q2: wd2}
        self.pairs = [{"wikidataId":Q, "musicbrainzId":M},
                      {"wikidataId":Q2, "musicbrainzId":M2}]

    def qualify(self, *, rows=None, pairs=None, entities=None, archive_date=DAY):
        sha = self.fixture.archive(self.rows if rows is None else rows)
        return batch.qualify(self.pairs if pairs is None else pairs,
                   self.entities if entities is None else entities,
                   archive=self.fixture.path, expected_sha=sha,
                   archive_date=archive_date, today=DAY, genre_attested=genre)

    def test_one_request_for_multiple_entities_no_musicbrainz_call(self):
        opener = Opener([{"success":1, "entities":self.entities}])
        transport = batch.WikidataBatchClient(opener)
        self.assertEqual(transport.fetch_entities([Q2,Q]), self.entities)
        request = opener.requests[0][0]
        self.assertEqual(len(opener.requests), 1)
        self.assertEqual(request.full_url.split("?")[0], batch.WD_API)
        params = parse_qs(urlsplit(request.full_url).query)
        self.assertEqual(params["ids"], [Q+"|"+Q2])
        self.assertEqual(params["props"], ["labels|claims"])
        self.assertIsNone(request.get_header("Authorization"))
        with self.assertRaises(ValueError):
            transport.fetch_entities([Q])

    def test_limits_and_partial_or_error_responses(self):
        for ids in ([Q,Q], ["not-a-qid"], ["Q"+str(i) for i in range(1,batch.MAX_BATCH_IDS+2)]):
            opener = Opener([])
            with self.assertRaises(ValueError):
                batch.WikidataBatchClient(opener).fetch_entities(ids)
            self.assertEqual(opener.requests, [])
        for data in ({"success":1,"entities":{Q:WD}},
                     {"success":0,"error":{"code":"maxlag"}},
                     {"success":1,"entities":{Q:WD,Q2:WD}}):
            with self.assertRaises(client.ServiceHeld):
                batch.WikidataBatchClient(Opener([data])).fetch_entities([Q,Q2])

    def test_http_hold_respects_retry_after(self):
        opener = Opener([HTTPError(batch.WD_API,429,"limited",{"Retry-After":"7200"},None)])
        with self.assertRaises(client.ServiceHeld) as caught:
            batch.WikidataBatchClient(opener).fetch_entities([Q,Q2])
        self.assertEqual(caught.exception.retry_after,7200)

    def test_signed_archive_and_fresh_entities_one_scan_multiple_proofs(self):
        result = self.qualify()
        self.assertEqual(result["rowsScanned"],2)
        self.assertEqual(result["qualifiedProofCount"],2)
        self.assertEqual({p["genreConfidence"] for p in result["privateProofs"]},
                         {"shared_genre","wikidata_only"})
        self.assertTrue(result["requiresEditorialAdmission"])
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertNotIn(M,str(batch.metrics(result)))

    def test_logo_claims_only_for_surviving_qualified_groups_and_no_public_metrics(self):
        def logo(name, rank="normal", prop="P154"):
            return {"rank": rank, "mainsnak": {"property": prop, "snaktype": "value",
                    "datatype": "commonsMedia", "datavalue": {"type": "string", "value": name}}}
        entities = copy.deepcopy(self.entities)
        entities[Q]["claims"]["P154"] = [logo("Band logo.svg"), logo("old.svg", "deprecated"),
                                          logo("../wrong.svg"), logo("photo.jpg", prop="P18")]
        entities[Q2]["claims"]["P18"] = [logo("Other photo.jpg", prop="P18")]
        report = self.qualify(entities=entities)
        self.assertEqual(report["logoFileHints"], [{"wikidataId": Q, "musicbrainzId": M,
                                                    "commonsFilenames": ["Band logo.svg"]}])
        self.assertNotIn("logoFileHints", batch.metrics(report))
        self.assertNotIn("logoFileHints", self.qualify(entities=entities, rows=self.rows+[self.rows[0]]))
        entities[Q]["claims"]["P154"] = [logo(str(i)+".svg") for i in range(13)]
        self.assertNotIn("logoFileHints", self.qualify(entities=entities))

    def test_conflicting_duplicate_or_changed_identity_not_qualified(self):
        result = self.qualify(rows=self.rows+[self.rows[0]])
        self.assertEqual(result["qualifiedProofCount"],1)
        changed = copy.deepcopy(self.entities)
        changed[Q]["claims"].pop("P434")
        self.assertEqual(self.qualify(entities=changed)["qualifiedProofCount"],1)

    def test_stale_archive_and_unrelated_input_refused(self):
        for date in (DAY-dt.timedelta(days=8),DAY+dt.timedelta(days=1)):
            with self.assertRaises(ValueError):
                self.qualify(archive_date=date)
        with self.assertRaises(ValueError):
            self.qualify(entities={Q:WD})
        with self.assertRaises(ValueError):
            self.qualify(pairs=[self.pairs[0],self.pairs[0]])

    def test_api_hold_diagnostics_are_allowlisted(self):
        for data, reason in (
                ({"error":{"code":"maxlag","info":"private detail"}}, "api_maxlag"),
                ({"error":{"code":"ratelimited"}}, "api_ratelimited"),
                ({"error":{"code":"untrusted label"}}, "api_error"),
                ({"warnings":{"detail":"untrusted"}}, "api_warning")):
            opener = Opener([data])
            with self.assertRaises(client.ServiceHeld) as caught:
                batch.WikidataBatchClient(opener).fetch_entities([Q,Q2])
            self.assertEqual(batch.hold_reason(caught.exception), reason)
            self.assertEqual(caught.exception.retry_after, 3600)
            self.assertEqual(len(opener.requests),1)
        self.assertEqual(batch.hold_reason(client.ServiceHeld("wikidata","Q123 confidential")), "other_service_hold")

    def test_full_lot_uses_four_serial_requests_of_at_most_fifty(self):
        qids = sorted("Q"+str(i) for i in range(1,201))
        chunks = [qids[i:i+50] for i in range(0,200,50)]
        responses = [{"success":1,"entities":{q:{"id":q} for q in chunk}}
                     for chunk in chunks]
        opener = Opener(responses)
        with patch.object(batch.time,"sleep") as pause:
            result = batch.WikidataBatchClient(opener).fetch_entities(qids)
        self.assertEqual(set(result),set(qids))
        self.assertEqual(len(opener.requests),4)
        self.assertEqual(pause.call_count,3)
        for entry in opener.requests:
            self.assertEqual(len(parse_qs(urlsplit(entry[0].full_url).query)["ids"][0].split("|")),50)

    def test_second_chunk_hold_stops_remaining_requests(self):
        qids = sorted("Q"+str(i) for i in range(1,201))
        first = {"success":1,"entities":{q:{"id":q} for q in qids[:50]}}
        opener = Opener([first,HTTPError(batch.WD_API,429,"limited",
                                        {"Retry-After":"7200"},None)])
        with patch.object(batch.time,"sleep") as pause:
            with self.assertRaises(client.ServiceHeld) as caught:
                batch.WikidataBatchClient(opener).fetch_entities(qids)
        self.assertEqual(caught.exception.retry_after,7200)
        self.assertEqual(len(opener.requests),2)
        self.assertEqual(pause.call_count,1)
