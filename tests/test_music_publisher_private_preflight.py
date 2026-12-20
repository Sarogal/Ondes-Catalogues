"""Unsigned private candidate replay against genuine pinned Git fixtures."""
import copy
import unittest
from unittest.mock import patch

from automation.concerts import approval_preflight as preflight
from scripts import concerts_cloud_sync as publisher
from scripts import concert_dynamic_existing_venue as dynamic
from scripts import music_publisher_registry_git as storage
import test_music_publisher_integrated_preview as integrated
import test_music_publisher_encyclopedia_event_replay as replay


class AuthenticatedPrivatePreflightTests(unittest.TestCase):
    def setUp(self):
        self.fixture = integrated.PublisherIntegratedMusicPreviewTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.git = self.fixture.git
        self.original = {"schema": publisher.SCHEMA, "approvals": []}
        self.proposed = copy.deepcopy(self.fixture.approvals)
        self.git.pub.put("docs/grossesondes/concerts-reference.json", replay.BASE)
        self.git.public_base = self.git.pub.commit()
        self.git.priv.put("automation/concerts/approved.json", self.original)
        self.git.private_base = self.git.priv.commit()
        self.context = self.git.load()
        for obj, attr, result in (
                (dynamic.official_source, "official_origin",
                 "https://nouveau-domaine-independant.fr/"),
                (dynamic, "safe_fetch", self.fixture.f.body)):
            guard = patch.object(obj, attr, return_value=result)
            guard.start()
            self.addCleanup(guard.stop)

    def preview(self, proposed=None, previous=None, reference=None):
        return preflight.select_authenticated_preview(
            self.original if previous is None else previous,
            self.proposed if proposed is None else proposed,
            replay.BASE if reference is None else reference,
            replay.BASE, replay.TODAY, music_snapshot=self.context)

    def test_unsigned_candidate_is_prevalidated_not_published_or_signed(self):
        stats, selected, rejected = self.preview()
        self.assertEqual(stats["newApprovals"], 1)
        self.assertEqual(stats["publishableEvents"], 1)
        self.assertTrue(stats["validatedByPublisher"])
        self.assertFalse(stats["applied"])
        self.assertFalse(stats["publicationAllowed"])
        self.assertEqual(selected, self.proposed)
        self.assertEqual(rejected, [])
        # Public merge remains unable to consume the unsigned proposal.
        with self.assertRaises(ValueError):
            publisher.merge(replay.BASE, replay.BASE, self.proposed, replay.TODAY,
                            music_snapshot=self.context)
        self.assertEqual(self.context.read_approvals(), self.original)
        self.assertEqual(self.git.pub.git("status", "--porcelain"), "")
        self.assertEqual(self.git.priv.git("status", "--porcelain"), "")

    def test_uncommitted_baseline_and_reference_mutation_refused(self):
        wrong = copy.deepcopy(replay.BASE)
        wrong["events"] = []
        with self.assertRaisesRegex(ValueError, "reference differs"):
            self.preview(reference=wrong)
        with self.assertRaises(ValueError):
            self.preview(previous=self.proposed)
        bad = copy.deepcopy(self.proposed)
        bad["newMetadata"] = True
        with self.assertRaisesRegex(ValueError, "metadata changed"):
            self.preview(proposed=bad)

    def test_duplicate_and_invalid_reviewer_refused(self):
        for mutation in ("duplicate", "reviewer", "date"):
            bad = copy.deepcopy(self.proposed)
            if mutation == "duplicate":
                bad["approvals"].append(copy.deepcopy(bad["approvals"][0]))
            elif mutation == "reviewer":
                bad["approvals"][0]["reviewedBy"] = "untrusted"
            else:
                bad["approvals"][0]["reviewedAt"] = "2000-01-01"
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                self.preview(proposed=bad)

    def test_wrong_event_date_and_missing_identity_still_held(self):
        for body in (self.fixture.f.body.replace("2027-03-05", "2027-03-06"),
                     self.fixture.f.body.replace("New Band", "Different Band")):
            with self.subTest(body=body[:80]), patch.object(dynamic, "safe_fetch",
                                        return_value=body):
                with self.assertRaises(preflight.PublisherRejections):
                    self.preview()
        self.assertEqual(self.context.read_approvals(), self.original)

    def test_subset_is_replayed_with_same_authenticated_baseline(self):
        mixed = copy.deepcopy(self.proposed)
        rejected = copy.deepcopy(mixed["approvals"][0])
        event = rejected["event"]
        event.update(id="go-c-20270306-new-band", date="2027-03-06",
                     officialUrl=event["officialUrl"] + "-unknown")
        rejected["officialEvidence"][0]["url"] = event["officialUrl"]
        mixed["approvals"].append(rejected)
        stats, selected, failures = self.preview(proposed=mixed)
        self.assertEqual(stats["newApprovals"], 1)
        self.assertEqual(selected, self.proposed)
        self.assertEqual([r["eventId"] for r in failures], [event["id"]])
        self.assertFalse(stats["applied"])
        self.assertEqual(self.context.read_approvals(), self.original)

    def test_archive_membership_can_prevalidate_without_genres(self):
        import json
        from pathlib import Path
        from scripts import music_archive_performer_scope as archive
        name, site = "Akercocke", "https://artist.example.org/"
        key = archive.editorial.stable_name_key(name)
        self.git.pub.put(storage.FESTIVAL_HISTORY_PATH,
                         {"schema": 2, "knownFestivals": []})
        path = storage.LICENSED_HELLFEST_PATH
        self.git.pub.put(path, json.loads(
            (Path(__file__).resolve().parents[1] / path).read_text()))
        self.git.pub.put(storage.MANUAL_EDITORIAL_PROFILES_PATH, {
            "schema": archive.editorial.SCHEMA, "profiles": {key: {
                "archiveName": name, "facts": {"officialWebsite": {
                    "value": site, "sources": [site],
                    "reviewedAt": replay.TODAY.isoformat()}}}}})
        self.git.public_base = self.git.pub.commit()
        self.context = self.git.load()
        signed = self.proposed["approvals"][0]
        names = [name, "Unknown One", "Unknown Two"]
        ids = ["akercocke", "unknown-one", "unknown-two"]
        signed["event"].update(title=" + ".join(names), artistIds=ids,
                                genres=[], id="go-c-20270305-akercocke")
        signed["newArtists"] = [{"id": i, "name": n} for i, n in zip(ids, names)]
        signed["officialEvidence"][0].update(
            officialArtistNames=names, checkedFields=list(dynamic.ARCHIVE_CHECKED),
            encyclopediaGenreSource=dynamic.ARCHIVE_SOURCE)
        person = {"@type": "MusicGroup", "name": name}
        body = replay.page(replay.EVENT, names=names, genres=False).replace(
            json.dumps(person), json.dumps(dict(person, url=site)))
        with patch.object(dynamic, "safe_fetch", return_value=body):
            stats, selected, rejected = self.preview()
        self.assertEqual(stats["newApprovals"], 1)
        self.assertEqual(selected["approvals"][0]["event"]["genres"], [])
        self.assertEqual(selected["approvals"][0]["event"]["artistIds"], ids)
        self.assertEqual(rejected, [])

    def test_concurrent_private_change_after_replay_blocks_preflight(self):
        actual = publisher._merge_verified_inputs
        def race(*args, **kwargs):
            result = actual(*args, **kwargs)
            self.git.priv.put("automation/concerts/approved.json", self.proposed)
            self.git.priv.commit()
            return result
        with patch.object(publisher, "_merge_verified_inputs", side_effect=race):
            with self.assertRaises(ValueError):
                self.preview()
        self.assertEqual(self.git.pub.git("status", "--porcelain"), "")


if __name__ == "__main__":
    unittest.main()
