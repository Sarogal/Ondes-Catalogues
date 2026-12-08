"""Offline reservation and pilot state transition regressions."""
import copy
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import musicbrainz_batch_pilot as pilot
from scripts import music_international_admission_client as client
import test_musicbrainz_batch_selection as fixtures

NOW = fixtures.NOW
DAY = fixtures.DAY


class BatchPilotTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.BatchSelectionTests()
        self.f.setUp()

    def reserve(self, state=None, now=NOW):
        f = self.f
        return pilot.reserve(pilot.empty() if state is None else state,
                            f.memory, f.checkpoint, f.reciprocal, f.single,
                            now=now, expected_sha=f.sha)

    def test_reserved_before_call_and_no_replay(self):
        old = pilot.empty()
        result, ticket = self.reserve(old)
        self.assertEqual(len(ticket["keys"]), 2)
        self.assertEqual(result["dailyRequests"], 1)
        self.assertEqual(old, pilot.empty())
        self.assertIsNone(self.reserve(result, NOW+1)[1])
        self.assertTrue(all(v["status"]=="reserved" for v in result["attempts"].values()))

    def test_hold_is_persisted_for_all_pairs(self):
        result, ticket = self.reserve()
        class Held:
            def fetch_entities(self, qids):
                raise client.ServiceHeld("wikidata", "http_429", 7200)
        observed = []
        with patch.object(pilot.dump, "digest", return_value=self.f.sha):
            updated, report = pilot.execute(result, ticket, now=NOW, archive=Path("fixture.tar.xz"),
                         archive_date=DAY, expected_sha=self.f.sha, genre_attested=bool, transport=Held(), observe_hold=observed.append)
        self.assertEqual(observed,["http_429"])
        self.assertIsNone(report)
        self.assertIsNone(updated["reservation"])
        self.assertEqual(updated["nextAllowedAt"], NOW+7200)
        self.assertTrue(all(v=={"status":"held","retryAt":NOW+7200}
                            for v in updated["attempts"].values()))

    def test_success_and_unconfirmed_are_distinct(self):
        result, ticket = self.reserve()
        q,m = pilot.scheduler.split_key(ticket["keys"][0])
        class Transport:
            def fetch_entities(self, qids):
                return {}
        report = {"privateProofs":[{"wikidataId":q,"musicbrainzId":m}]}
        with patch.object(pilot.batch,"qualify",return_value=report), \
                patch.object(pilot.dump, "digest", return_value=self.f.sha):
            updated, proof = pilot.execute(result,ticket,now=NOW,archive=Path("fixture.tar.xz"),
                     archive_date=DAY,expected_sha=self.f.sha,genre_attested=bool,transport=Transport())
        self.assertEqual(proof,report)
        self.assertEqual(updated["attempts"][ticket["keys"][0]]["status"],"qualified")
        self.assertEqual(updated["attempts"][ticket["keys"][1]]["status"],"unconfirmed")
        self.assertIsNone(self.reserve(updated,NOW+3601)[1])
        self.assertFalse(updated["eventPublicationAllowed"])

    def test_interrupted_reservation_never_replayed(self):
        result,ticket = self.reserve()
        with self.assertRaises(ValueError):
            pilot.abandon(result,now=NOW+3599)
        updated=pilot.abandon(result,now=NOW+3600)
        self.assertIsNone(updated["reservation"])
        self.assertEqual(updated["nextAllowedAt"],NOW+7200)
        with self.assertRaises(ValueError):
            pilot.execute(updated,ticket,now=NOW+3601,archive=None,
                         archive_date=DAY,expected_sha=self.f.sha,genre_attested=bool)

    def test_wrong_archive_or_ticket_no_network(self):
        result,ticket=self.reserve()
        for bad,sha in ((dict(ticket,reservedAt=NOW-1),self.f.sha),(ticket,"0"*64)):
            with patch.object(pilot.batch,"WikidataBatchClient") as transport:
                with self.assertRaises(ValueError):
                    pilot.execute(result,bad,now=NOW,archive=None,archive_date=DAY,
                                  expected_sha=sha,genre_attested=bool)
                transport.assert_not_called()
        bad=copy.deepcopy(result)
        bad["reservation"]["keys"].pop()
        with self.assertRaises(ValueError):
            pilot.validate(bad)

    def test_actual_archive_digest_must_match_before_network(self):
        result, ticket = self.reserve()
        with TemporaryDirectory() as folder:
            archive = Path(folder) / "artist.tar.xz"
            archive.write_bytes(b"corrupted archive")
            with patch.object(pilot.batch, "WikidataBatchClient") as transport:
                with self.assertRaises(ValueError):
                    pilot.execute(result, ticket, now=NOW, archive=archive,
                                  archive_date=DAY, expected_sha=self.f.sha,
                                  genre_attested=bool)
                transport.assert_not_called()
        self.assertEqual(result["reservation"], ticket)

    def test_full_lot_reserves_two_hundred_before_network(self):
        import uuid
        pool = [{"wikidataId":"Q"+str(i),
                 "musicbrainzId":str(uuid.UUID(int=i))}
                for i in range(1,251)]
        with patch.object(pilot.selection,"select",return_value=pool):
            state,ticket = self.reserve()
        self.assertEqual(len(ticket["keys"]),200)
        self.assertEqual(state["dailyRequests"],1)
        self.assertEqual(len(state["attempts"]),200)
        self.assertTrue(all(v["status"]=="reserved" for v in state["attempts"].values()))
        self.assertIsNone(self.reserve(state,NOW+3601)[1])


    def test_service_hold_reduces_next_daily_lot_then_normal_completion_restores_cap(self):
        import uuid
        pool = [{"wikidataId":"Q"+str(i),
                 "musicbrainzId":str(uuid.UUID(int=i))}
                for i in range(1,301)]

        class Held:
            def fetch_entities(self, qids):
                raise client.ServiceHeld("wikidata", "api_maxlag", 7200)

        class Healthy:
            def fetch_entities(self, qids):
                self.qids = qids
                return {}

        with patch.object(pilot.selection, "select", return_value=pool) as select, \
                patch.object(pilot.dump, "digest", return_value=self.f.sha):
            state, ticket = self.reserve()
            self.assertEqual(len(ticket["keys"]), 200)
            state, report = pilot.execute(state, ticket, now=NOW, archive=Path("fixture.tar.xz"),
                    archive_date=DAY, expected_sha=self.f.sha, genre_attested=bool, transport=Held())
            self.assertIsNone(report)
            self.assertIsNone(self.reserve(state, NOW+1)[1])
            self.assertEqual(state["dailyRequests"], 1)

            next_day = NOW+86400
            state, ticket = self.reserve(state, next_day)
            self.assertEqual(select.call_args.kwargs["limit"], 50)
            self.assertEqual(len(ticket["keys"]), 50)
            self.assertEqual(state["dailyRequests"], 1)
            transport = Healthy()
            with patch.object(pilot.batch, "qualify", return_value={"privateProofs":[]}):
                state, report = pilot.execute(state, ticket, now=next_day,
                        archive=Path("fixture.tar.xz"), archive_date=pilot.scheduler.day_for(next_day),
                        expected_sha=self.f.sha, genre_attested=bool, transport=transport)
            self.assertEqual(len(transport.qids), 50)
            self.assertIsNotNone(report)
            state, ticket = self.reserve(state, next_day+86400)
            self.assertEqual(select.call_args.kwargs["limit"], 200)
            self.assertEqual(len(ticket["keys"]), 200)
            self.assertEqual(state["dailyRequests"], 1)
            self.assertFalse(state["eventPublicationAllowed"])
