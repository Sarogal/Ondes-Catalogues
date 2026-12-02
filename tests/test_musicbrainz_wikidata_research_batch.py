"""Offline regression checks for paginated research -> signed dump hints."""
import copy
import datetime as dt
import unittest
from unittest.mock import patch

from scripts import musicbrainz_wikidata_research_batch as research
from scripts import musicbrainz_directory_batch as batch
from test_musicbrainz_artist_dump import M, N

TODAY = dt.date(2026, 12, 2)


def row(qid, ids, **extra):
    result = {"qid": qid, "musicbrainzIdHints": ids, "labels": ["private-name"],
              "firstObserved": TODAY.isoformat(), "lastObserved": TODAY.isoformat()}
    for key in ("identityAuthenticated", "genreAuthenticated",
                "officialWebsiteAuthenticated", "concertVerified",
                "publicationAllowed", "identifierConflict", "externalNameAmbiguous",
                "localNameAmbiguous", "identityReviewRequired"):
        result[key] = False
    result.update(extra)
    return result


def state(*rows):
    return {"schema": research.CYCLE_SCHEMA, "publicationAllowed": False,
            "approvalsProposed": 0,
            "research": {"schema": research.RESEARCH_SCHEMA,
                         "publicationAllowed": False, "approvalsProposed": 0,
                         "asOf": TODAY.isoformat(),
                         "wikidataCandidates": {r["qid"]: r for r in rows}}}


class WikidataResearchBatchTests(unittest.TestCase):
    def test_new_artists_without_local_catalogue_or_second_api_observation(self):
        data = state(row("Q1", [M]), row("Q2", [N]))
        before = copy.deepcopy(data)
        expected = [{"wikidataId": "Q1", "musicbrainzId": M, "blockedDates": 0},
                    {"wikidataId": "Q2", "musicbrainzId": N, "blockedDates": 0}]
        self.assertEqual(research.hints(data, today=TODAY), expected)
        self.assertEqual(data, before)
        with patch.object(batch, "reconcile_pairs") as scan:
            research.reconcile(data, today=TODAY, archive=None, expected_sha=None)
            scan.assert_called_once_with(expected, archive=None, expected_sha=None)

    def test_recomputed_global_conflicts_even_with_false_flags(self):
        data = state(row("Q1", [M]), row("Q2", [M, N]))
        self.assertEqual(research.hints(data, today=TODAY), [])
        data = state(row("Q1", [M], externalNameAmbiguous=True), row("Q2", []))
        self.assertEqual(research.hints(data, today=TODAY), [])

    def test_claimed_authority_future_date_and_malformed_ids_rejected(self):
        for bad in (row("Q1", [M], publicationAllowed=True),
                    row("Q1", [M], lastObserved="2026-12-03"),
                    row("Q1", ["invalid"]), row("Q1", [M, M])):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    research.hints(state(bad), today=TODAY)

    def test_shared_scan_rejects_duplicate_ids_before_io(self):
        with patch.object(batch.dump, "scan") as scan:
            for pairs in ([{"wikidataId": "Q1", "musicbrainzId": M},
                           {"wikidataId": "Q1", "musicbrainzId": N}],
                          [{"wikidataId": "Q1", "musicbrainzId": M},
                           {"wikidataId": "Q2", "musicbrainzId": M}]):
                with self.assertRaises(ValueError):
                    batch.reconcile_pairs(pairs, archive=None, expected_sha=None)
            scan.assert_not_called()
