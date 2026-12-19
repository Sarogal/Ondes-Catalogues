"""Common read-only name index; no event authorization or identity merge."""
import copy
import datetime as dt
import unittest

from scripts import music_common_name_index as index
from scripts import music_publisher_admission_registry as historical
from scripts import music_private_single_source_registry as single
from scripts import music_international_admission_registry as international
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre
from test_music_publisher_directory_scope import wd_state, reciprocal_state, Q, M

CAT = {"schemaVersion":1,"artists":[{"id":"local","name":"Local Band",
       "aliases":["Local Alias"]}],"events":[{"id":"old","title":"Local Band",
       "artistIds":["local"],"genres":["metal"],"status":"confirmed"}]}
EMPTY = {"schemaVersion":1,"artists":[],"events":[]}


def build(current=None, history=None, ss=None, rs=None, today=None):
    current = copy.deepcopy(CAT if current is None else current)
    history = historical.advance(historical.empty(), CAT, genre_attested=genre) if history is None else history
    return index.NameIndex(current, history, wd_state() if ss is None else ss,
        international.empty() if rs is None else rs, genre_attested=genre, today=today)


class CommonNameIndexTests(unittest.TestCase):
    def test_exact_name_alias_and_archived_admission(self):
        for current in (CAT, EMPTY):
            idx = build(current)
            for name in ("local band","LOCAL ALIAS","Example Band"):
                result = idx.lookup(name)
                self.assertEqual(result["status"],"accepted_identity_candidate")
                self.assertTrue(result["requiresIndependentEventIdentity"])
                self.assertFalse(result["eventPublicationAllowed"])
            self.assertEqual(idx.counts()["acceptedIdentityRecords"],2)

    def test_unknown_and_folded_only_are_not_admitted(self):
        idx = build()
        self.assertEqual(idx.lookup("Unknown")["status"],"unknown")
        self.assertEqual(idx.lookup("Locál Band")["status"],"needs_identity_review")
        self.assertIsNone(idx.lookup("Locál Band")["identityKey"])

    def test_cross_registry_homonym_never_merges(self):
        idx = build(rs=reciprocal_state())
        self.assertEqual(idx.lookup("Example Band")["status"],"ambiguous")
        self.assertIsNone(idx.lookup("Example Band")["identityKey"])

    def test_historical_and_local_alias_collision(self):
        current = copy.deepcopy(CAT)
        current["artists"].append({"id":"other","name":"Example Bánd","aliases":[]})
        idx = build(current)
        self.assertEqual(idx.lookup("Example Band")["status"],"ambiguous")

    def test_revocation_across_registries(self):
        rs = international.revoke(reciprocal_state(),wikidata_id=Q,musicbrainz_id=M)
        self.assertEqual(build(rs=rs).lookup("Example Band")["status"],"known_not_accepted")
        ss = single.revoke(wd_state(),source="wikidata",identifier=Q)
        self.assertEqual(build(ss=ss,rs=reciprocal_state()).lookup("Example Band")["status"],
                         "known_not_accepted")

    def test_current_correction_invalidates_old_admission(self):
        current = copy.deepcopy(CAT)
        current["editorialExclusions"] = [{"eventId":"old"}]
        self.assertEqual(build(current).lookup("Local Band")["status"],"known_not_accepted")

    def test_future_admission_does_not_count_as_accepted_yet(self):
        idx = build(today=dt.date(2026, 12, 3))
        self.assertEqual(idx.lookup("Example Band")["status"],"known_not_accepted")
        self.assertEqual(idx.lookup("Local Band")["status"],"accepted_identity_candidate")

    def test_archive_collision_is_not_implicit_cross_registry_identity(self):
        import json
        from pathlib import Path
        from scripts.music_publisher_registry_git import LICENSED_HELLFEST_PATH
        artifact = json.loads((Path(__file__).resolve().parents[1] /
                               LICENSED_HELLFEST_PATH).read_text(encoding="utf-8"))
        local = copy.deepcopy(CAT)
        local["artists"][0]["aliases"].append("Alice in Chains")
        def read():
            return index.NameIndex(local, historical.empty(), single.empty(),
                international.empty(), today=dt.date(2026, 12, 19), genre_attested=genre,
                reviewed_archive={"licensedHistoricalReview": artifact})
        self.assertEqual(read().lookup("Alice in Chains")["status"], "ambiguous")
        self.assertIsNone(read().lookup("Alice in Chains")["identityKey"])
        artifact["editions"][0]["lineup"].append("Candidate Forged In Archive")
        with self.assertRaises(ValueError):
            read()
