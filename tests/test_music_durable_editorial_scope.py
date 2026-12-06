"""Shadow policy: durable scope is distinct from an event genre or approval."""
import copy
import datetime as dt
import unittest

from scripts import music_durable_editorial_scope as durable
from scripts import music_publisher_admission_registry as historical
from scripts import music_private_single_source_registry as single
from scripts import music_international_admission_registry as international
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre
from test_music_common_name_index import CAT, EMPTY
from test_music_publisher_directory_scope import wd_state, reciprocal_state, person, WD_URL, MB_URL, Q, M

DAY = dt.date(2026, 12, 6)
URL = "https://venue.example/event"


def evaluate(*people, current=None, history=None, ss=None, rs=None,
             today=DAY, proposed="new-event", **raw_fields):
    current = copy.deepcopy(CAT if current is None else current)
    history = historical.advance(historical.empty(), CAT, genre_attested=genre) if history is None else history
    raw = {"@type":"MusicEvent","url":URL,"performer":list(people),**raw_fields}
    return durable.evaluate(raw,official_url=URL,proposed_event_id=proposed,
        today=today,current=current,history=history,
        single_state=single.empty() if ss is None else ss,
        international_state=international.empty() if rs is None else rs,
        genre_attested=genre)


class DurableEditorialScopeTests(unittest.TestCase):
    def test_historical_name_and_alias_survive_rotation_without_copying_genres(self):
        for current in (CAT,EMPTY):
            for name in ("Local Band","Local Alias"):
                report = evaluate(person(name=name),current=current)
                self.assertEqual(report["coveredPerformers"],1)
                self.assertEqual(report["performerScopes"][0]["source"],"historical")
                self.assertFalse(report["genreMetadataCopied"])
                self.assertFalse(report["eventPublicationAllowed"])
                self.assertNotIn("genres",report["performerScopes"][0])

    def test_historical_self_admission_and_revocation_held(self):
        self.assertEqual(evaluate(person(name="Local Band"),proposed="old")["coveredPerformers"],0)
        current = copy.deepcopy(CAT)
        current["editorialExclusions"] = [{"eventId":"old"}]
        self.assertEqual(evaluate(person(name="Local Band"),current=current)["coveredPerformers"],0)

    def test_reciprocal_admission_with_name_or_one_matching_identifier(self):
        for links in ((),(WD_URL,),(MB_URL,),(WD_URL,MB_URL)):
            report = evaluate(person(*links),rs=reciprocal_state())
            self.assertEqual(report["coveredPerformers"],1)
            self.assertEqual(report["performerScopes"][0]["source"],"reciprocal")
            self.assertEqual(report["performerScopes"][0]["identityBasis"],
                             "attributed_directory_id" if links else "exact_official_name")

    def test_single_source_admission_and_unknown_support(self):
        report = evaluate(person(),person(name="Unknown Support"),ss=wd_state())
        self.assertEqual(report["coveredPerformers"],1)
        self.assertFalse(report["allPerformersCovered"])
        self.assertIsNone(report["performerScopes"][1])
        self.assertFalse(report["eventPublicationAllowed"])

    def test_conflicting_explicit_ids_type_and_homonyms_are_held(self):
        for p in (person("https://www.wikidata.org/wiki/Q8"),
                  person(**{"@type":"Person"}), person(name="Example Bánd")):
            self.assertEqual(evaluate(p,rs=reciprocal_state())["coveredPerformers"],0)
        self.assertEqual(evaluate(person(),ss=wd_state(),rs=reciprocal_state())["coveredPerformers"],0)
        self.assertEqual(evaluate(person(WD_URL,name="Local Band"))["coveredPerformers"],0)

    def test_future_and_cross_registry_revocations_held(self):
        self.assertEqual(evaluate(person(),rs=reciprocal_state(),
                                  today=dt.date(2026,12,3))["coveredPerformers"],0)
        revoked = single.revoke(wd_state(),source="wikidata",identifier=Q)
        self.assertEqual(evaluate(person(),ss=revoked,rs=reciprocal_state())["coveredPerformers"],0)

    def test_explicit_genre_and_untrusted_bill_not_overridden(self):
        for p,fields in ((person(genre=["Jazz"]),{}),(person(),{"genre":["Jazz"]}),
                         (person(),{"url":"https://other.example/event"}),
                         (person(),{"@type":"Event"})):
            with self.assertRaises(ValueError):
                evaluate(p,rs=reciprocal_state(),**fields)
        with self.assertRaises(ValueError):
            evaluate(person(),person(),rs=reciprocal_state())
