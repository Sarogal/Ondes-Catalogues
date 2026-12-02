import copy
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


if __name__ == "__main__":
    unittest.main()
