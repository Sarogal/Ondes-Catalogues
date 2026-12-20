"""Reviewed independent artists enter common research, never event authority."""
import copy
import datetime as dt
import json
from pathlib import Path
import unittest

from automation.concerts import festival_music_encyclopedia as research
from automation.concerts import music_editorial_profiles as editorial
from automation.concerts import music_admission_authority as authority
from scripts import music_archive_performer_scope as proof
from scripts import music_publisher_registry_git as storage
from scripts import music_targeted_admission_plan as targeted
from scripts import music_common_name_index as common
from scripts import music_publisher_admission_registry as historical
from scripts import music_private_single_source_registry as single
from scripts import music_international_admission_registry as international
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre
import test_music_publisher_registry_git as git_fixture

ROOT = Path(__file__).resolve().parents[1]
DAY = dt.date(2026, 12, 20)
NAMES = {"ParaVerse", "CVLWR", "UDDU", "Minnesänger"}
CAT = {"schemaVersion": 1, "artists": [], "events": []}
LOCAL = {"schema": research.ENCYCLOPEDIA, "artists": {},
         "publicationAllowed": False, "approvalsProposed": 0}
FESTIVALS = {"schema": 1, "festivals": []}


class ManualAdmissionsTests(unittest.TestCase):
    def setUp(self):
        self.admissions = json.loads((ROOT / storage.MANUAL_EDITORIAL_ADMISSIONS_PATH).read_text())
        self.keys = {editorial.stable_name_key(n) for n in NAMES}
        profiles = json.loads((ROOT / storage.MANUAL_EDITORIAL_PROFILES_PATH).read_text())
        self.profiles = dict(profiles, profiles={k: profiles["profiles"][k] for k in self.keys})
        self.archive = {"schema": 2, "knownFestivals": [],
                        editorial.ADMISSION_FIELD: self.admissions,
                        "manualEditorialProfiles": self.profiles}

    def index(self, archive, current=CAT):
        return common.NameIndex(current, historical.empty(), single.empty(),
            international.empty(), today=DAY, genre_attested=genre, reviewed_archive=archive)

    def test_four_real_admissions_project_without_fabricated_festivals(self):
        result = research.build(LOCAL, FESTIVALS, DAY, archive=self.archive)
        self.assertEqual(set(result["festivalNames"]), self.keys)
        for key, row in result["festivalNames"].items():
            self.assertTrue(row["futureConcertResearchEnabled"])
            self.assertEqual(row["universeMembership"]["basis"], "manual_editorial_decision")
            self.assertFalse(row["publicationAllowed"])
            self.assertNotIn("archiveObservations", row)
            self.assertEqual(row["historicalFestivalSlugs"], [])
            self.assertIn("genres", row["manualProfile"]["facts"])
            self.assertIn("country", row["manualProfile"]["facts"])
        # Research-only runs keep existing trusted membership unchanged.
        refreshed = research.build(LOCAL, FESTIVALS, DAY, prior=result)
        self.assertEqual(refreshed["festivalNames"], result["festivalNames"])
        projected = authority.build(LOCAL, result, international.empty(), today=DAY,
                                    revoked_events=set(), revoked_artists=set())
        self.assertEqual(projected["counts"]["admittedReferences"], 4)
        self.assertFalse(projected["publicationAllowed"])
        idx = self.index(self.archive)
        self.assertEqual(idx.counts()["manualAdmissionReferences"], 4)
        self.assertEqual(idx.counts()["archiveAdmissionReferences"], 0)
        self.assertEqual(set(editorial.search_names(self.archive, DAY)), NAMES)
        for name in NAMES:
            row = idx.lookup(name)
            self.assertEqual(row["status"], "accepted_identity_candidate")
            self.assertTrue(row["requiresIndependentEventIdentity"])
            self.assertFalse(row["eventPublicationAllowed"])
        self.assertEqual(idx.lookup("Civil War")["status"], "unknown")

    def test_committed_source_is_used_and_withdrawal_is_immediate(self):
        git = git_fixture.GitStorageTests()
        git.setUp()
        self.addCleanup(git.doCleanups)
        git.put(storage.FESTIVAL_HISTORY_PATH, {"schema": 2, "knownFestivals": []})
        git.put(storage.MANUAL_EDITORIAL_ADMISSIONS_PATH, self.admissions)
        git.put(storage.MANUAL_EDITORIAL_PROFILES_PATH, self.profiles)
        base = git.commit()
        archive = targeted.committed_archive(git.root, base)
        self.assertEqual(self.index(archive).counts()["manualAdmissionReferences"], 4)
        self.assertEqual(set(proof.current_profiles(git.root, base, DAY)), self.keys)
        # A dirty working copy cannot change the pinned membership.
        git.put(storage.MANUAL_EDITORIAL_ADMISSIONS_PATH, dict(self.admissions, admissions={}))
        self.assertEqual(self.index(targeted.committed_archive(git.root, base)).counts()["manualAdmissionReferences"], 4)
        git.put(storage.MANUAL_EDITORIAL_PROFILES_PATH, dict(self.profiles, profiles={}))
        new = git.commit()
        self.assertEqual(self.index(targeted.committed_archive(git.root, new)).counts()["manualAdmissionReferences"], 0)
        self.assertEqual(proof.current_profiles(git.root, new, DAY), {})

    def test_homonyms_invalid_provenance_and_unverified_event_are_not_promoted(self):
        current = copy.deepcopy(CAT)
        current["artists"].append({"id": "other", "name": "CVLWR", "aliases": []})
        self.assertEqual(self.index(self.archive, current).lookup("CVLWR")["status"], "ambiguous")
        bad = copy.deepcopy(self.archive)
        next(iter(bad[editorial.ADMISSION_FIELD]["admissions"].values()))["sources"] = []
        with self.assertRaises(ValueError):
            self.index(bad)
        profiles = editorial.manual_profiles(self.archive, editorial.membership(self.archive, DAY), DAY)
        url = "https://venue.example/event"
        raw = {"@type": "MusicEvent", "url": url,
               "performer": {"@type": "MusicGroup", "name": "UDDU"}}
        self.assertIsNone(proof.matched(raw, url, profiles, set()))
        raw["performer"]["url"] = "https://uddu.bandcamp.com/"
        self.assertEqual(proof.matched(raw, url, profiles, set()), editorial.stable_name_key("UDDU"))
        self.assertIsNone(proof.matched(raw, url, profiles, {"uddu"}))
