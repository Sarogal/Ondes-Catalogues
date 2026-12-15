"""Private pilot storage regressions using real local Git; no network."""
import copy
import json
import unittest
from unittest.mock import patch

from scripts import musicbrainz_batch_pilot_storage as store
from scripts import musicbrainz_match_storage as match
from scripts import music_international_admission_client as client
from scripts import music_international_admission_contract as contract
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre
from test_music_international_admission_contract import WD, MB, external
from test_musicbrainz_artist_dump import M
from test_musicbrainz_batch_selection import Q
import test_musicbrainz_match_storage as git_fixtures
import test_musicbrainz_batch_selection as selection_fixtures

NOW = selection_fixtures.NOW
DAY = selection_fixtures.DAY


class BatchPilotStorageTests(unittest.TestCase):
    def setUp(self):
        self.git = git_fixtures.MatchStorageTests()
        self.git.setUp()
        self.addCleanup(self.git.doCleanups)
        self.selection = selection_fixtures.BatchSelectionTests()
        self.selection.setUp()
        g, s = self.git, self.selection
        g.source.write_text(json.dumps(s.checkpoint), encoding="utf-8")
        (g.repo / match.GENRE_TARGET).write_text(json.dumps(s.memory), encoding="utf-8")
        g.base = g.commit()
        self.target = g.repo / store.TARGET

    def reserve(self, *, preview=True, bootstrap=True, now=NOW):
        g, s = self.git, self.selection
        return store.reserve(g.repo, g.base, s.reciprocal, s.single,
                             now=now, expected_sha=s.sha, preview=preview,
                             allow_bootstrap=bootstrap)

    def commit_reservation(self):
        self.reserve(preview=False)
        self.git.base = self.git.commit()
        envelope, _ = store.load(self.git.repo, self.git.base)
        return envelope["pilot"]["reservation"]

    def complete(self, ticket, transport):
        g, s = self.git, self.selection
        return store.complete(g.repo, g.base, ticket, now=NOW,
                              archive=g.archive, archive_date=DAY,
                              expected_sha=s.sha, genre_attested=genre,
                              transport=transport)

    def test_preview_and_explicit_bootstrap(self):
        with self.assertRaises(ValueError):
            self.reserve(bootstrap=False)
        self.assertEqual(self.reserve()["reservedCount"], 2)
        self.assertFalse(self.target.exists())
        self.reserve(preview=False)
        self.assertEqual(self.git.git("status", "--porcelain"), "?? " + store.TARGET)
        store.validate(json.loads(self.target.read_bytes()))
        with self.assertRaises(ValueError):
            store.load(self.git.repo, self.git.base, allow_bootstrap=True)

    def test_committed_reservation_not_replayed(self):
        ticket = self.commit_reservation()
        self.assertEqual(self.reserve()["status"], "previous_reservation_held")
        self.assertEqual(self.reserve(preview=False, now=NOW+3600)["status"], "recovered")
        self.git.base = self.git.commit()
        with patch.object(store.pilot, "execute") as execute:
            with self.assertRaises(ValueError):
                self.complete(ticket, object())
            execute.assert_not_called()

    def test_held_result_persisted_without_proof(self):
        ticket = self.commit_reservation()
        class Held:
            def fetch_entities(self, qids):
                raise client.ServiceHeld("wikidata", "http_429", 7200)
        with patch.object(store.pilot.dump, "digest", return_value=self.selection.sha):
            self.assertEqual(self.complete(ticket, Held())["status"], "held")
        self.git.base = self.git.commit()
        state, _ = store.load(self.git.repo, self.git.base)
        self.assertEqual(state["pilot"]["nextAllowedAt"], NOW+7200)
        self.assertEqual(state["reports"], {})

    def test_proof_and_qualified_state_written_together(self):
        ticket = self.commit_reservation()
        wd, mb = copy.deepcopy((WD, MB))
        wd['id'] = Q
        wd['claims']['P434'] = [external(M)]
        mb['id'] = M
        mb['relations'][0]['url']['resource'] = contract.WIKIDATA + Q
        proof = contract.verify(wd, mb, expected_qid=Q, expected_mbid=M, genre_attested=genre)
        self.assertIn(store.pilot.scheduler.pair_key(Q,M), ticket["keys"])
        report = {"schema": store.REPORT_SCHEMA, "sourceSha256": self.selection.sha,
                  "archiveDate": DAY.isoformat(), "observedOn": DAY.isoformat(),
                  "candidatePairs": 2, "rowsScanned": 2, "identityMatches": 1,
                  "qualifiedProofCount": 1, "unconfirmedCount": 1, "privateProofs": [proof],
                  "requiresEditorialAdmission": True, "eventPublicationAllowed": False,
                  "commercialReuseCleared": False}
        class Transport:
            def fetch_entities(self, qids):
                return {}
        with patch.object(store.pilot.dump, "digest", return_value=self.selection.sha), \
                patch.object(store.pilot.batch, "qualify", return_value=report):
            self.assertEqual(self.complete(ticket, Transport())["qualifiedProofCount"], 1)
        self.git.base = self.git.commit()
        envelope, _ = store.load(self.git.repo, self.git.base)
        self.assertEqual(envelope["reports"][DAY.isoformat()], report)
        extended = copy.deepcopy(envelope)
        extended["reports"][DAY.isoformat()]["logoFileHints"] = [
            {"wikidataId": Q, "musicbrainzId": M, "commonsFilenames": ["Band logo.svg"]}]
        store.validate(extended)
        for changes in ({"wikidataId": "Q99999999"}, {"commonsFilenames": ["../bad.svg"]},
                        {"musicbrainzId": "not-a-match"}):
            invalid = copy.deepcopy(extended)
            invalid["reports"][DAY.isoformat()]["logoFileHints"][0].update(changes)
            with self.assertRaises(ValueError):
                store.validate(invalid)
        invalid = copy.deepcopy(envelope)
        invalid["reports"] = {}
        with self.assertRaises(ValueError):
            store.validate(invalid)
        invalid = copy.deepcopy(envelope)
        invalid["reports"][DAY.isoformat()]["privateProofs"][0]["eventPublicationAllowed"] = True
        with self.assertRaises(ValueError):
            store.validate(invalid)

    def test_deleted_state_and_ref_change_are_refused(self):
        self.commit_reservation()
        self.target.unlink()
        self.git.base = self.git.commit()
        with self.assertRaises(ValueError):
            self.reserve(preview=False)
        self.assertFalse(self.target.exists())
        self.git.git("update-ref", "-d", "refs/remotes/origin/main")
        with self.assertRaises(ValueError):
            self.reserve()
