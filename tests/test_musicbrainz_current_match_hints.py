import copy
import datetime as dt
import unittest

from scripts import musicbrainz_current_match_hints as adapter
from scripts import musicbrainz_match_history as history
from scripts import music_international_admission_scheduler as scheduler
from test_musicbrainz_artist_dump import M, N
from test_musicbrainz_match_history import report, INPUT
from test_musicbrainz_wikidata_research_batch import row, state

DAY = dt.date(2026, 12, 2)


class CurrentMatchHintTests(unittest.TestCase):
    def memory(self, *pairs):
        return history.incorporate(history.empty(), report(*pairs),
                                   today=DAY, input_sha=INPUT)

    def test_only_intersection_of_current_matches_and_current_candidates(self):
        memory = self.memory(("Q1", M))
        checkpoint = state(row("Q1", [M]), row("Q2", [N]))
        before = copy.deepcopy((memory, checkpoint))
        result = adapter.hints(memory, checkpoint, today=DAY)
        self.assertEqual(result, [{"wikidataId": "Q1", "musicbrainzId": M,
                                   "blockedDates": 0}])
        self.assertEqual((memory, checkpoint), before)
        planned, ticket = scheduler.reserve(scheduler.empty(), result, now=1796198400)
        self.assertTrue(ticket)
        self.assertEqual(planned["admissions"]["artists"], {})
        self.assertFalse(planned["eventPublicationAllowed"])

    def test_new_conflict_removal_or_ambiguity_excludes_old_match(self):
        memory = self.memory(("Q1", M))
        for checkpoint in (state(row("Q2", [N])),
                           state(row("Q1", [M], externalNameAmbiguous=True)),
                           state(row("Q1", [M]), row("Q2", [M, N])),
                           state(row("Q1", [N]))):
            self.assertEqual(adapter.hints(memory, checkpoint, today=DAY), [])

    def test_historical_only_pairs_not_reused(self):
        old = self.memory(("Q1", M), ("Q2", N))
        updated = history.incorporate(old, report(("Q2", N)), today=DAY,
                                      input_sha="c" * 64)
        self.assertEqual(len(updated["history"]), 2)
        result = adapter.hints(updated, state(row("Q1", [M]), row("Q2", [N])), today=DAY)
        self.assertEqual([x["wikidataId"] for x in result], ["Q2"])

    def test_stale_empty_future_and_unauthorized_state(self):
        checkpoint = state(row("Q1", [M]))
        memory = self.memory(("Q1", M))
        self.assertEqual(adapter.hints(history.empty(), checkpoint, today=DAY), [])
        self.assertEqual(adapter.hints(memory, checkpoint,
                                      today=DAY + dt.timedelta(days=8)), [])
        self.assertEqual(len(adapter.hints(memory, checkpoint,
                                        today=DAY + dt.timedelta(days=7))), 1)
        with self.assertRaises(ValueError):
            adapter.hints(memory, checkpoint, today=DAY - dt.timedelta(days=1))
        memory["genreAuthenticated"] = True
        with self.assertRaises(ValueError):
            adapter.hints(memory, checkpoint, today=DAY)
