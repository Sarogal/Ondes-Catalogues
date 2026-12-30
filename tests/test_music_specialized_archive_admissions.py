"""Reviewed historical lineups confer musical membership, not event authority."""
import copy
import datetime as dt
import unittest

from automation.concerts import festival_music_encyclopedia as seed
from automation.concerts import music_editorial_profiles as editorial
from automation.concerts import music_specialized_archive_admissions as registry
from test_music_editorial_profiles import archive, ENC, FEST, read
from test_music_admission_authority import build, navigation

DAY = dt.date(2026, 12, 30)


def reviewed_rows():
    return [row for row in read("reviews/grossesondes-music-historical-editions.json")["editions"]
            if row["slug"] == "bloodstock-open-air"]


def active():
    return {"schema": "grossesondes.music.international-admissions.v1",
            "eventPublicationAllowed": False, "artists": {},
            "revokedWikidataIds": [], "revokedMusicBrainzIds": []}


class SpecializedArchiveAdmissions(unittest.TestCase):
    def test_committed_editions_and_end_to_end_admission(self):
        rows = reviewed_rows()
        self.assertEqual(len(rows), 16)
        self.assertEqual(sum(len(row["lineup"]) for row in rows), 1139)
        expected = {seed.stable_name_key(name) for row in rows for name in row["lineup"]}
        self.assertEqual(len(expected), 881)
        a = archive()
        before = editorial.membership(a, DAY)
        a["knownFestivals"].extend(rows)
        report = seed.build(ENC, FEST, DAY, archive=a)
        members = editorial.membership(a, DAY)
        self.assertEqual(set(members), set(before) | expected)
        self.assertEqual(len(set(members) - set(before)), 610)
        self.assertEqual(len(members), 2496)
        self.assertEqual({key for key, row in members.items()
                          if "bloodstock-open-air" in row["membership"].get("festivals", [])}, expected)
        projection = build(ENC, report, active(), today=DAY,
                           revoked_events=set(), revoked_artists=set())
        self.assertEqual(projection["counts"]["admittedReferences"], len(members))
        self.assertEqual(projection["counts"]["concertResearchEligibleReferences"], len(members))
        self.assertFalse(projection["publicationAllowed"])
        self.assertEqual(projection["approvalsProposed"], 0)
        new_key = sorted(expected - set(before))[0]
        row = report["festivalNames"][new_key]
        result = navigation.lookup(projection["nameIndex"], row["observedNames"][0])
        self.assertEqual(result["references"], [{"source": "festival_name", "reference": new_key}])
        self.assertFalse(result["identityResolved"])
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertTrue(row["futureConcertResearchEnabled"])
        for flag in ("identityAuthenticated", "genreAuthenticated", "concertVerified", "publicationAllowed"):
            self.assertFalse(row[flag])
        offline = seed.build(ENC, FEST, DAY, prior=report)
        self.assertEqual(offline["festivalNames"][new_key]["universeMembership"],
                         row["universeMembership"])

    def test_same_slug_and_domain_do_not_authorize_unreviewed_or_changed_rows(self):
        row = reviewed_rows()[0]
        for change in ({"lineup": ["Not in reviewed lineup"]},
                       {"corroboratingSource": "https://example.org/fake"},
                       {"source": "https://bloodstock.uk.com/unreviewed"},
                       {"startDate": "2021-01-01", "endDate": "2021-01-02"},
                       {"cancelled": True}):
            with self.subTest(change=change):
                a = {"schema": 2, "knownFestivals": [dict(row, **change)]}
                self.assertEqual(editorial.membership(a, DAY), {})
        self.assertEqual(editorial.membership({"schema": 2, "knownFestivals": [row]},
                                             dt.date(2010, 1, 1)), {})
        ordinary = dict(row, slug="unrelated-generalist-festival")
        self.assertEqual(editorial.membership({"schema": 2, "knownFestivals": [ordinary]}, DAY), {})

    def test_projection_refuses_nonreviewed_provenance(self):
        a = {"schema": 2, "knownFestivals": reviewed_rows()}
        report = seed.build(ENC, FEST, DAY, archive=a)
        key = seed.stable_name_key(reviewed_rows()[0]["lineup"][0])
        row = report["festivalNames"][key]
        for obs in row["archiveObservations"]:
            self.assertTrue(registry.reviewed_observation(obs))
        invalid = copy.deepcopy(report)
        for obs in invalid["festivalNames"][key]["archiveObservations"]:
            obs["source"] = "https://bloodstock.uk.com/fabricated"
        projection = build(ENC, invalid, active(), today=DAY,
                           revoked_events=set(), revoked_artists=set())
        match = navigation.lookup(projection["nameIndex"], row["observedNames"][0])
        self.assertEqual(match["references"], [])
        self.assertEqual(projection["counts"]["admittedReferences"], 880)
