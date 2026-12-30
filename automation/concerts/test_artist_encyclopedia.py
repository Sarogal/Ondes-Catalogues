"""Offline contract tests for the private artist encyclopedia."""
import copy
import datetime as dt
import json
from pathlib import Path
import unittest

import artist_encyclopedia as encyclopedia
import artist_genre_preflight as preflight
import artist_genre_knowledge as knowledge
import open_world_frontier as frontier
import open_world_artist_genre as open_world

DAY = dt.date(2026, 11, 30)
URL = "https://band.example.org/"
CAT = {"schemaVersion": 1, "artists": [
    {"id": "one", "name": "First Band", "aliases": ["First"]},
    {"id": "two", "name": "Second Band", "aliases": []}],
    "events": [{"artistIds": ["one", "two"], "genres": ["Death Metal"], "status": "confirmed"},
               {"id": "solo-two", "title": "Second Band", "artistIds": ["two"], "genres": ["Punk"], "status": "confirmed"}]}
MANIFEST = {"schema": preflight.SOURCE_SCHEMA, "sources": [
    {"artistId": "one", "url": URL, "sourceRole": "artist_official", "enabled": True}]}
OFFICIAL = {"schema": preflight.SCHEMA, "publicationAllowed": False,
            "approvalsProposed": 0, "verifiedArtists": [{
                "schema": knowledge.SCHEMA, "artistId": "one", "artistName": "First Band",
                "sourceUrl": URL, "manifestSourceUrl": URL, "verifiedAt": DAY.isoformat(),
                "genres": ["Black Metal"], "evidenceKind": "first-party-artist-structured-profile",
                "scope": "individual_artist_not_event", "publicationAllowed": False,
                "approvalsProposed": 0, "eventDateLocationAndLineupProved": False}]}


class EncyclopediaTests(unittest.TestCase):
    def test_seed_and_distinct_evidence_scopes(self):
        before = copy.deepcopy((CAT, MANIFEST, OFFICIAL))
        report = encyclopedia.build(CAT, MANIFEST, DAY, official=OFFICIAL)
        first, second = report["artists"]["one"], report["artists"]["two"]
        self.assertEqual(first["individualGenreEvidence"][0]["genres"], ["Black Metal"])
        self.assertEqual(first["singleArtistEventGenreHints"], [])
        self.assertEqual(second["individualGenreEvidence"], [])
        self.assertEqual(second["singleArtistEventGenreHints"], ["Punk"])
        self.assertFalse(report["publicationAllowed"])
        self.assertEqual((CAT, MANIFEST, OFFICIAL), before)

    def test_editorial_eligibility_distinguishes_individual_and_solo_bill_proof(self):
        report = encyclopedia.build(CAT, MANIFEST, DAY, official=OFFICIAL)
        first = report["artists"]["one"]["editorialEligibility"]
        second = report["artists"]["two"]["editorialEligibility"]
        self.assertEqual(first["basis"], ["verified_individual_genre"])
        self.assertEqual(second["basis"], ["confirmed_published_solo_bill"])
        self.assertEqual(second["publishedSoloEventIds"], ["solo-two"])
        self.assertEqual(report["counts"]["editoriallyAcceptedArtists"], 2)
        for row in (first, second):
            self.assertEqual(row["status"], "accepted")
            self.assertEqual(row["scope"], "artist_music_only")
            self.assertFalse(row["eventPublicationAllowed"])
        self.assertFalse(report["publicationAllowed"])
        self.assertEqual(report["artists"]["two"]["individualGenreEvidence"], [])

    def test_editorial_eligibility_never_infers_from_mixed_bill_or_ambiguous_evidence(self):
        cat = copy.deepcopy(CAT)
        cat["events"] = [{"id": "mixed", "title": "First Band + Second Band",
                          "artistIds": ["one", "two"], "genres": ["Punk"],
                          "status": "confirmed"}]
        for extra in (
            {"id": "unconfirmed", "title": "Second Band", "artistIds": ["two"],
             "genres": ["Punk"], "status": "announced"},
            {"id": "electronic", "title": "Second Band", "artistIds": ["two"],
             "genres": ["Hardcore Techno"], "status": "confirmed"},
            {"id": "wrong-title", "title": "First Band", "artistIds": ["two"],
             "genres": ["Punk"], "status": "confirmed"},
            {"id": "excluded", "title": "Second Band", "artistIds": ["two"],
             "genres": ["Punk"], "status": "confirmed"},
        ):
            cat["events"].append(extra)
        cat["editorialExclusions"] = [{"eventId": "excluded"}]
        report = encyclopedia.build(cat, MANIFEST, DAY)
        self.assertEqual(report["counts"]["editoriallyAcceptedArtists"], 0)
        cat["events"] = copy.deepcopy(CAT["events"])
        cat["artists"].append({"id": "three", "name": "Second Band", "aliases": []})
        report = encyclopedia.build(cat, MANIFEST, DAY)
        self.assertEqual(report["counts"]["editoriallyAcceptedArtists"], 0)

    def test_confirmed_multi_artist_bill_nominates_all_without_admission_or_genre_leak(self):
        cat = copy.deepcopy(CAT)
        bill = {"id": "multi", "title": "First Band + Second Band",
                "date": "2026-12-01", "officialUrl": "https://venue.example.org/bill",
                "artistIds": ["one", "two"], "genres": ["Punk"], "status": "confirmed"}
        cat["events"] = [bill]
        report = encyclopedia.build(cat, MANIFEST, DAY)
        self.assertEqual(report["counts"]["artistsWithConcertAdmissionNominations"], 2)
        self.assertEqual(report["counts"]["nonAdmittedArtistsWithConcertAdmissionNominations"], 2)
        for aid in ("one", "two"):
            row = report["artists"][aid]
            receipt, = row["concertAdmissionNominations"]
            self.assertEqual(receipt["eventId"], "multi")
            self.assertEqual(receipt["artistId"], aid)
            self.assertEqual(receipt["sourceUrl"], bill["officialUrl"])
            self.assertTrue(receipt["requiresEditorialReview"])
            self.assertFalse(receipt["eventPublicationAllowed"])
            self.assertEqual(row["editorialEligibility"]["status"], "pending")
            self.assertEqual(row["individualGenreEvidence"], [])
        self.assertEqual(report["counts"]["editoriallyAcceptedArtists"], 0)

        later = DAY + dt.timedelta(days=2)
        rotated = dict(cat, events=[])
        next_report = encyclopedia.build(rotated, MANIFEST, later, prior=report)
        for aid in ("one", "two"):
            self.assertEqual(next_report["artists"][aid]["concertAdmissionNominations"],
                             report["artists"][aid]["concertAdmissionNominations"])
        excluded = dict(rotated, editorialExclusions=[{"eventId": "multi"}])
        self.assertEqual(encyclopedia.build(excluded, MANIFEST, later, prior=report)
                         ["counts"]["artistsWithConcertAdmissionNominations"], 0)
        retired = dict(rotated, artists=[cat["artists"][0]], retiredArtistIds=["two"])
        self.assertEqual(encyclopedia.build(retired, MANIFEST, later, prior=report)
                         ["artists"]["two"]["concertAdmissionNominations"], [])
        corrected = dict(cat, events=[dict(bill, artistIds=["one"])])
        self.assertEqual(encyclopedia.build(corrected, MANIFEST, later, prior=report)
                         ["counts"]["artistsWithConcertAdmissionNominations"], 0)

    def test_multi_artist_nomination_refuses_incomplete_or_conflicting_bill(self):
        cat = copy.deepcopy(CAT)
        bill = {"id": "multi", "title": "First Band + Second Band",
                "date": "2026-12-01", "officialUrl": "https://venue.example.org/bill",
                "artistIds": ["one", "two"], "genres": ["Punk"], "status": "confirmed"}
        for change in ({"status": "announced"}, {"artistIds": ["one", "unknown"]},
                       {"artistIds": ["one", "one"]}, {"officialUrl": "http://example.org"},
                       {"date": "invalid"}):
            with self.subTest(change=change):
                cat["events"] = [dict(bill, **change)]
                report = encyclopedia.build(cat, MANIFEST, DAY)
                self.assertEqual(report["counts"]["artistsWithConcertAdmissionNominations"], 0)
        # Genre labels are not admission criteria for a nomination. Even a
        # misclassified public bill must never make its artists accepted.
        cat["events"] = [dict(bill, genres=["Hardcore Techno"])]
        report = encyclopedia.build(cat, MANIFEST, DAY)
        self.assertEqual(report["counts"]["artistsWithConcertAdmissionNominations"], 2)
        self.assertEqual(report["counts"]["editoriallyAcceptedArtists"], 0)
        cat["events"] = [bill, copy.deepcopy(bill)]
        self.assertEqual(encyclopedia.build(cat, MANIFEST, DAY)
                         ["counts"]["artistsWithConcertAdmissionNominations"], 0)

    def test_editorial_eligibility_does_not_reactivate_retired_artist_from_prior_report(self):
        old = encyclopedia.build(CAT, MANIFEST, DAY, official=OFFICIAL)
        cat = {"schemaVersion": 1, "artists": [CAT["artists"][0]],
               "events": [], "retiredArtistIds": ["two"]}
        report = encyclopedia.build(cat, MANIFEST, DAY, prior=old)
        self.assertEqual(report["artists"]["two"]["editorialEligibility"]["status"],
                         "inactive")
        self.assertEqual(report["artists"]["two"]["editorialEligibility"]["basis"], [])
        self.assertEqual(report["counts"]["editoriallyAcceptedArtists"], 0)

    def test_admission_history_survives_rotation_without_granting_publication_authority(self):
        old = encyclopedia.build(CAT, MANIFEST, DAY)
        self.assertEqual(old["artists"]["two"]["editorialEligibility"]["status"], "accepted")
        cat = dict(CAT, events=[])
        next_day = DAY + dt.timedelta(days=1)
        report = encyclopedia.build(cat, MANIFEST, next_day, prior=old)
        row = report["artists"]["two"]
        self.assertEqual(row["editorialAdmissionHistory"][0]["eventId"], "solo-two")
        self.assertEqual(row["editorialAdmissionHistory"][0]["firstObserved"], DAY.isoformat())
        self.assertEqual(row["editorialEligibility"]["historicalSoloEventIds"], ["solo-two"])
        self.assertTrue(row["editorialEligibility"]["historicalAdmissionRequiresIndependentReview"])
        self.assertEqual(row["editorialEligibility"]["status"], "pending")
        self.assertFalse(row["editorialEligibility"]["eventPublicationAllowed"])
        self.assertEqual(report["counts"]["artistsWithAdmissionHistory"], 1)
        self.assertFalse(report["publicationAllowed"])

    def test_admission_history_respects_correction_exclusion_retirement_and_identity_changes(self):
        old = encyclopedia.build(CAT, MANIFEST, DAY)
        for scenario in ("correction", "exclusion", "retirement", "rename", "collision"):
            with self.subTest(scenario=scenario):
                cat = copy.deepcopy(CAT)
                if scenario == "correction":
                    cat["events"][1]["genres"] = ["Jazz"]
                elif scenario == "exclusion":
                    cat["events"] = []
                    cat["editorialExclusions"] = [{"eventId": "solo-two"}]
                elif scenario == "retirement":
                    cat["events"] = []
                    cat["artists"] = cat["artists"][:1]
                    cat["retiredArtistIds"] = ["two"]
                elif scenario == "rename":
                    cat["events"] = []
                    cat["artists"][1]["name"] = "Different Band"
                else:
                    cat["events"] = []
                    cat["artists"].append({"id": "three", "name": "Second Band", "aliases": []})
                report = encyclopedia.build(cat, MANIFEST, DAY + dt.timedelta(days=1), prior=old)
                row = report["artists"]["two"]
                self.assertEqual(row["editorialAdmissionHistory"], [])
                self.assertNotEqual(row["editorialEligibility"]["status"], "accepted")

    def test_old_eligibility_flag_alone_does_not_create_admission_history(self):
        old = encyclopedia.build(CAT, MANIFEST, DAY)
        old["artists"]["two"].pop("editorialAdmissionHistory")
        report = encyclopedia.build(dict(CAT, events=[]), MANIFEST,
                                    DAY + dt.timedelta(days=1), prior=old)
        self.assertEqual(report["artists"]["two"]["editorialAdmissionHistory"], [])
        self.assertEqual(report["artists"]["two"]["editorialEligibility"]["status"], "pending")

    def test_archive_survives_without_events_and_retirement_removes_active_proof(self):
        old = encyclopedia.build(CAT, MANIFEST, DAY, official=OFFICIAL)
        day = DAY + dt.timedelta(days=1)
        empty = dict(CAT, events=[])
        next_report = encyclopedia.build(empty, MANIFEST, day, official=OFFICIAL, prior=old)
        self.assertEqual(next_report["artists"]["one"]["firstSeen"], DAY.isoformat())
        self.assertEqual(next_report["artists"]["one"]["individualGenreEvidence"][0]["verifiedAt"],
                         DAY.isoformat())
        removed = dict(empty, artists=[CAT["artists"][1]], retiredArtistIds=["one"])
        report = encyclopedia.build(removed, MANIFEST, day, official=OFFICIAL, prior=old)
        self.assertEqual(report["artists"]["one"]["status"], "retired")
        self.assertEqual(report["artists"]["one"]["individualGenreEvidence"], [])
        self.assertEqual(report["artists"]["one"]["officialSourceUrls"], [])

    def test_homonyms_unverified_and_expired_facts_do_not_become_official(self):
        same = dict(CAT, artists=CAT["artists"] + [
            {"id": "three", "name": "First Band", "aliases": []}])
        report = encyclopedia.build(same, MANIFEST, DAY, official=OFFICIAL)
        self.assertEqual(report["counts"]["withVerifiedIndividualGenres"], 0)
        facts = {}
        for i, url in enumerate((URL, "https://other.example.org/")):
            facts[str(i)] = {"artistName": "First Band", "sourceUrl": url,
                "genreEvidenceUrl": url, "genres": ["Punk"],
                "identityKey": frontier.identity("artist", "First Band"),
                "firstVerifiedAt": DAY.isoformat(), "lastVerifiedAt": DAY.isoformat(),
                "evidenceKind": "unverified-origin-artist-structured-profile",
                "officialDomainVerified": False, "publicationAllowed": False,
                "eventDateLocationAndLineupProved": False}
        unverified = {"schema": open_world.SCHEMA, "publicationAllowed": False,
                      "approvalsProposed": 0, "facts": facts}
        report = encyclopedia.build(CAT, MANIFEST, DAY + dt.timedelta(days=61),
                                    official=OFFICIAL, unverified=unverified)
        self.assertEqual(report["counts"]["withVerifiedIndividualGenres"], 0)
        self.assertEqual(len(report["unresolvedProfiles"]), 2)
        self.assertFalse(any(row["fresh"] for row in report["unresolvedProfiles"].values()))

    def test_real_catalogue_is_covered_without_network(self):
        root = Path(__file__).resolve().parents[2]
        cat = json.loads((root / "docs/grossesondes/concerts.json").read_text("utf-8"))
        sources = json.loads((root / "automation/concerts/artist-tour-sources.json").read_text("utf-8"))
        report = encyclopedia.build(cat, sources, DAY)
        self.assertEqual(set(report["artists"]), {a["id"] for a in cat["artists"]})
        self.assertEqual(report["counts"]["catalogueIdentities"], len(cat["artists"]))
        self.assertEqual(report["counts"]["withVerifiedIndividualGenres"], 0)


if __name__ == "__main__":
    unittest.main()
