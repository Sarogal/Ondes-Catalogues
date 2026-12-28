"""Read-only common rehearsal tests; no external signature or API requests."""
import datetime as dt
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import music_wikidata_common_preview as preview
import test_musicbrainz_batch_pilot_preview as fixtures

NOW = fixtures.NOW


class CommonPreviewTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.BatchPreviewTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.g = self.fixture.private.git
        self.public = self.fixture.public.repo
        self.public_base = self.fixture.public.base
        self.repo = self.g.repo
        self.sha = self.fixture.private.selection.sha
        self.g.source.write_bytes(preview.git_store.encode(dict(
            preview.git_store.decode(self.g.source.read_bytes()), pages={})))
        names = self.repo / preview.match.NAME_RESEARCH
        state = preview.git_store.decode(names.read_bytes())
        state["dueNames"] = 4
        names.write_bytes(preview.git_store.encode(state))
        for path, state in ((preview.match.TARGET, preview.hints.history.empty()),
                            (preview.match.ENCYCLOPEDIA, {}),
                            (preview.match.INTAKE_REGISTRY, {"schema":"grossesondes.concert.intake.v1","items":{}}),
                            (preview.store.TARGET, preview.store.empty())):
            (self.repo / path).write_bytes(preview.git_store.encode(state))
        self.g.base = self.g.commit()
        preview.shared.bootstrap(self.repo, self.g.base)
        self.g.base = self.g.commit()
        self.base = self.g.base
        remote = patch.object(preview.remote, "remote_head", side_effect=lambda repo:
                              self.public_base if repo == self.public else self.base)
        remote.start()
        self.addCleanup(remote.stop)

    def report(self, sha=None):
        return preview.run(self.public, self.public_base, self.repo, self.base,
                           now=NOW, archive_sha=sha)

    def test_memory_only_excludes_batch_but_reports_candidates(self):
        result = self.report()
        self.assertEqual(result["candidateCount"], 2)
        self.assertIn(result["lane"], ("discovery", "name_research"))
        self.assertFalse(result["archiveAuthenticated"])
        self.assertFalse(result["reservationWritten"])
        self.assertFalse(result["networkQualificationAllowed"])
        self.assertEqual(self.g.git("status", "--porcelain"), "")

    def test_matching_archive_is_required_for_batch(self):
        self.assertEqual(self.report(self.sha)["lane"], "batch_qualification")
        self.assertTrue(self.report(self.sha)["archiveMatchesScreening"])
        result = self.report("0"*64)
        self.assertTrue(result["archiveAuthenticated"])
        self.assertFalse(result["archiveMatchesScreening"])
        self.assertNotEqual(result["lane"], "batch_qualification")

    def test_signature_failure_refuses_before_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("SHA256SUMS","SHA256SUMS.asc","artist.tar.xz"):
                (root/name).write_bytes(b"x")
            with patch.object(preview.subprocess, "run", return_value=
                              subprocess.CompletedProcess([],1,b"",b"")):
                with patch.object(preview.dump,"digest") as digest:
                    with self.assertRaises(ValueError):
                        preview.verified_archive(root,root,now=NOW)
                    digest.assert_not_called()

    def test_verified_signature_must_match_archive_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("SHA256SUMS","SHA256SUMS.asc","artist.tar.xz"):
                (root/name).write_bytes(b"x")
            with patch.object(preview.subprocess, "run", return_value=
                              subprocess.CompletedProcess([],0,b"status",b"")), \
                 patch.object(preview.dump,"signed_manifest_digest",return_value=self.sha), \
                 patch.object(preview.dump,"digest",return_value="0"*64):
                with self.assertRaises(ValueError):
                    preview.verified_archive(root,root,now=NOW)

    def test_expired_archive_refused_without_gpg(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(preview.subprocess,"run") as run:
                with self.assertRaises(ValueError):
                    preview.verified_archive(tmp,tmp,now=NOW+10*86400)
                run.assert_not_called()

    def test_weekly_booking_overrides_only_one_existing_name_slot(self):
        day = dt.datetime.fromtimestamp(NOW,dt.timezone.utc)
        monday = (day + dt.timedelta(days=(7-day.weekday())%7)).replace(
            hour=14,minute=49,second=0,microsecond=0)
        if monday.timestamp() < NOW:
            monday += dt.timedelta(days=7)
        at = int(monday.timestamp())
        result = preview.run(self.public,self.public_base,self.repo,self.base,now=at)
        self.assertEqual(result["lane"],"name_research")
        self.assertEqual(result["nameAction"],"booking_roster")
        self.assertFalse(result["reservationWritten"])
        self.assertFalse(result["networkQualificationAllowed"])
        other = preview.run(self.public,self.public_base,self.repo,self.base,now=at+7200)
        self.assertNotEqual(other["nameAction"],"booking_roster")
        self.assertEqual(self.g.git("status","--porcelain"),"")

    def test_roster_wakes_directory_with_zero_previous_due_count(self):
        from test_music_targeted_admission_plan import entry
        names = {"schema": preview.targeted.NAME_SCHEMA, "publicationAllowed": False,
                 "approvalsProposed": 0, "entries": {}, "dueNames": 0}
        registry = {"schema": "grossesondes.concert.intake.v1", "items": {}}
        single = preview.memories.single.empty()
        reciprocal = preview.targeted.international.empty()
        day = preview.store.pilot.scheduler.day_for(NOW)
        args = (registry, names, single, reciprocal)
        self.assertIsNone(preview.name_action(*args, now=NOW))
        self.assertEqual(preview.name_action(*args, now=NOW, booking_names=["New"]), "directory")
        names["entries"]["new"] = entry("New", "Q1", checkedAt=day.isoformat())
        self.assertEqual(preview.name_action(*args, now=NOW, booking_names=["New"]), "targeted")

    def test_weekly_wacken_overrides_only_one_existing_name_slot(self):
        day = dt.datetime.fromtimestamp(NOW,dt.timezone.utc)
        tuesday = (day + dt.timedelta(days=(1-day.weekday())%7)).replace(
            hour=14,minute=49,second=0,microsecond=0)
        if tuesday.timestamp() < NOW:
            tuesday += dt.timedelta(days=7)
        at = int(tuesday.timestamp())
        result = preview.run(self.public,self.public_base,self.repo,self.base,now=at)
        self.assertEqual(result["lane"],"name_research")
        self.assertEqual(result["nameAction"],"wacken_ticket")
        self.assertFalse(result["reservationWritten"])
        self.assertFalse(result["networkQualificationAllowed"])
        other = preview.run(self.public,self.public_base,self.repo,self.base,now=at+7200)
        self.assertNotEqual(other["nameAction"],"wacken_ticket")
        self.assertEqual(self.g.git("status","--porcelain"),"")


    def test_wacken_wakes_directory_with_zero_previous_due_count(self):
        from test_music_targeted_admission_plan import entry
        names = {"schema": preview.targeted.NAME_SCHEMA, "publicationAllowed": False,
                 "approvalsProposed": 0, "entries": {}, "dueNames": 0}
        registry = {"schema": "grossesondes.concert.intake.v1", "items": {}}
        single = preview.memories.single.empty()
        reciprocal = preview.targeted.international.empty()
        day = preview.store.pilot.scheduler.day_for(NOW)
        args = (registry, names, single, reciprocal)
        self.assertIsNone(preview.name_action(*args, now=NOW))
        self.assertEqual(preview.name_action(*args, now=NOW, wacken_names=["New"]), "directory")
        names["entries"]["new"] = entry("New", "Q1", checkedAt=day.isoformat())
        self.assertEqual(preview.name_action(*args, now=NOW, wacken_names=["New"]), "targeted")


    def test_weekly_summer_breeze_overrides_only_one_existing_name_slot(self):
        day = dt.datetime.fromtimestamp(NOW,dt.timezone.utc)
        wednesday = (day + dt.timedelta(days=(2-day.weekday())%7)).replace(
            hour=14,minute=49,second=0,microsecond=0)
        if wednesday.timestamp() < NOW:
            wednesday += dt.timedelta(days=7)
        at = int(wednesday.timestamp())
        result = preview.run(self.public,self.public_base,self.repo,self.base,now=at)
        self.assertEqual(result["lane"],"name_research")
        self.assertEqual(result["nameAction"],"summer_breeze")
        self.assertFalse(result["reservationWritten"])
        self.assertFalse(result["networkQualificationAllowed"])
        other = preview.run(self.public,self.public_base,self.repo,self.base,now=at+7200)
        self.assertNotEqual(other["nameAction"],"summer_breeze")
        self.assertEqual(self.g.git("status","--porcelain"),"")



    def test_summer_breeze_wakes_directory_with_zero_previous_due_count(self):
        from test_music_targeted_admission_plan import entry
        names = {"schema": preview.targeted.NAME_SCHEMA, "publicationAllowed": False,
                 "approvalsProposed": 0, "entries": {}, "dueNames": 0}
        registry = {"schema": "grossesondes.concert.intake.v1", "items": {}}
        single = preview.memories.single.empty()
        reciprocal = preview.targeted.international.empty()
        day = preview.store.pilot.scheduler.day_for(NOW)
        args = (registry, names, single, reciprocal)
        self.assertIsNone(preview.name_action(*args, now=NOW))
        self.assertEqual(preview.name_action(*args, now=NOW, summer_breeze_names=["New"]), "directory")
        names["entries"]["new"] = entry("New", "Q1", checkedAt=day.isoformat())
        self.assertEqual(preview.name_action(*args, now=NOW, summer_breeze_names=["New"]), "targeted")


