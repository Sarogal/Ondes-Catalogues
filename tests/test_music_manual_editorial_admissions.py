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

    def test_shared_website_between_membership_origins_is_not_identity(self):
        # The same reviewed URL in an archive and manual profile is not an
        # independent artist identifier; the musical admissions are intact.
        git = git_fixture.GitStorageTests()
        git.setUp()
        self.addCleanup(git.doCleanups)
        archive_name = "Akercocke"
        archive_key = editorial.stable_name_key(archive_name)
        manual_name = "UDDU"
        manual_key = editorial.stable_name_key(manual_name)
        site = "https://shared.example/artist"
        qid = "Q999999999"
        def fact(value):
            return {"value": value, "sources": [site], "reviewedAt": DAY.isoformat()}
        git.put(storage.FESTIVAL_HISTORY_PATH, {"schema": 2, "knownFestivals": []})
        git.put(storage.MANUAL_EDITORIAL_ADMISSIONS_PATH, self.admissions)
        path = storage.LICENSED_HELLFEST_PATH
        git.put(path, json.loads((ROOT / path).read_text()))
        profiles = copy.deepcopy(self.profiles)
        profiles["profiles"][archive_key] = {
            "archiveName": archive_name, "facts": {"officialWebsite": fact(site)}}
        profiles["profiles"][manual_key]["facts"].update(
            officialWebsite=fact(site), wikidataId=fact(qid))
        git.put(storage.MANUAL_EDITORIAL_PROFILES_PATH, profiles)
        base = git.commit()
        raw = {"@type": "MusicEvent", "url": "https://venue.example/event",
               "performer": {"@type": "MusicGroup", "name": "", "url": site}}
        for name, basis, key in (
            (archive_name, "validated_festival_archives", archive_key),
            (manual_name, "manual_editorial_decision", manual_key),
        ):
            with self.subTest(name=name):
                selected = proof.current_profiles(git.root, base, DAY, membership_basis=basis)
                self.assertIn(key, selected)
                self.assertTrue(selected[key]["sharedOfficialWebsite"])
                raw["performer"]["name"] = name
                self.assertIsNone(proof.matched(raw, raw["url"], selected, set()))
        # Independent reviewed ID still corroborates the exact artist.
        selected = proof.current_profiles(git.root, base, DAY,
                                          membership_basis="manual_editorial_decision")
        raw["performer"]["sameAs"] = "https://www.wikidata.org/wiki/" + qid
        self.assertEqual(proof.matched(raw, raw["url"], selected, set()), manual_key)
        self.assertIsNone(proof.matched(raw, raw["url"], selected, set(),
                                       blocked_keys={"wikidata:" + qid}))
        # Removing only the other reviewed link restores the original path.
        del profiles["profiles"][archive_key]
        git.put(storage.MANUAL_EDITORIAL_PROFILES_PATH, profiles)
        new = git.commit()
        raw["performer"].pop("sameAs")
        selected = proof.current_profiles(git.root, new, DAY,
                                          membership_basis="manual_editorial_decision")
        self.assertEqual(proof.matched(raw, raw["url"], selected, set()), manual_key)
        self.assertEqual(git.git("status", "--porcelain"), "")

    def test_manual_proof_type_reaches_actual_publisher_without_festival_claim(self):
        from unittest.mock import patch
        from automation.concerts import dynamic_osm_official_proposals as proposals
        from scripts import concerts_cloud_sync as publisher
        from scripts import concert_dynamic_existing_venue as validator
        import test_music_concerts_blocked_preview as fixtures
        from test_concerts_dynamic_existing_venue import BASE, EVENT, VENUE_ID, page

        f = fixtures.BlockedPreviewTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        git = f.git
        git.pub.put(storage.FESTIVAL_HISTORY_PATH, {"schema": 2, "knownFestivals": []})
        git.pub.put(storage.MANUAL_EDITORIAL_ADMISSIONS_PATH, self.admissions)
        git.pub.put(storage.MANUAL_EDITORIAL_PROFILES_PATH, self.profiles)
        git.public_base = git.pub.commit()
        # Musical metadata is optional: keep only identity corroboration.
        profiles = copy.deepcopy(self.profiles)
        uid = editorial.stable_name_key("UDDU")
        profile = profiles["profiles"][uid]
        profile["facts"] = {"officialWebsite": profile["facts"]["officialWebsite"]}
        git.pub.put(storage.MANUAL_EDITORIAL_PROFILES_PATH, profiles)
        git.public_base = git.pub.commit()
        context = git.load()
        name, site = "UDDU", "https://uddu.bandcamp.com/"
        names = [name, "Unknown Opener"]
        f.candidate["leadArtist"] = name
        raw = {"@type": "MusicGroup", "name": name}
        body = page(EVENT, names=names, genres=False).replace(
            json.dumps(raw), json.dumps(dict(raw, url=site)))
        origin = "https://nouveau-domaine-independant.fr/"
        def propose(html, snapshot):
            with patch.object(proposals.official_source, "official_origin", return_value=origin), \
                 patch.object(proposals.verified.official_source, "official_origin", return_value=origin):
                return proposals.propose(f.row, snapshot._catalogue, DAY,
                    fetch=lambda *_: html, music_snapshot=snapshot)
        signed = propose(body, context)
        self.assertEqual(signed["event"]["genres"], [])
        self.assertEqual(signed["officialEvidence"][0]["officialArtistNames"], names)
        self.assertEqual(signed["officialEvidence"][0]["encyclopediaGenreSource"],
                         validator.EDITORIAL_SOURCE)
        self.assertNotEqual(validator.EDITORIAL_SOURCE, validator.ARCHIVE_SOURCE)
        self.assertEqual(git.pub.git("status", "--porcelain"), "")
        self.assertEqual(git.priv.git("status", "--porcelain"), "")
        for bad in (page(EVENT, names=names, genres=False),
                    body.replace(site, "https://unrelated.example/"),
                    body.replace("2027-03-05", "2027-03-06")):
            with self.assertRaises(ValueError):
                propose(bad, context)

        def replay(approval):
            ledger = {"schema": publisher.SCHEMA, "approvals": [approval]}
            git.priv.put("automation/concerts/approved.json", ledger)
            git.private_base = git.priv.commit()
            snapshot = git.load()
            with patch.object(validator.official_source, "official_origin", return_value=origin), \
                 patch.object(validator, "safe_fetch", return_value=body):
                return publisher.merge(BASE, BASE, ledger, DAY, music_snapshot=snapshot)

        result, stats = replay(signed)
        self.assertEqual(stats["newEvents"], 1, stats.get("held"))
        self.assertEqual(result["events"][-1]["genres"], [])
        self.assertEqual(result["events"][-1]["artistIds"], signed["event"]["artistIds"])
        forged = copy.deepcopy(signed)
        forged["officialEvidence"][0]["encyclopediaGenreSource"] = validator.ARCHIVE_SOURCE
        _, stats = replay(forged)
        self.assertEqual(stats["newEvents"], 0)
        self.assertTrue(stats["held"])
        self.assertEqual(git.pub.git("status", "--porcelain"), "")
        self.assertEqual(git.priv.git("status", "--porcelain"), "")
