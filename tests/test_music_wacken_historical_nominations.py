"""Offline end-to-end Wacken archive seed and authority boundaries."""
import copy
from datetime import date
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from automation.concerts import festival_music_encyclopedia as encyclopedia
from automation.concerts import music_editorial_profiles as editorial
from automation.concerts import music_wacken_historical_nominations as wacken
from automation.concerts import open_world_wikidata as directory
from scripts import music_publisher_registry_git as storage
from scripts import music_targeted_admission_plan as planner
from test_music_targeted_admission_plan import entry, run

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 12, 28)
PATH = storage.WACKEN_HISTORICAL_RESEARCH_PATH
ARTIFACT = json.loads((ROOT / PATH).read_bytes())
BASE = {"schema": 2, "knownFestivals": []}


class WackenHistoricalResearchTests(unittest.TestCase):
    def test_inventory_and_holds(self):
        rows = wacken.review_artifact(ARTIFACT)
        names = {encyclopedia.name_key(n) for row in rows for n in row["lineup"]}
        self.assertEqual(len(rows), 30)
        self.assertEqual(sum(len(row["lineup"]) for row in rows), 2481)
        self.assertEqual(len(names), 1540)
        self.assertNotIn("wacken firefighters", names)
        self.assertNotIn("martin kesici (special guest)", names)
        self.assertIn("blind guardian", names)
        self.assertEqual({row["startDate"][:4] for row in rows}, {str(y) for y in range(1990, 2020)})

    def test_nominated_not_admitted_and_repeat_is_idempotent(self):
        archive = dict(BASE, **{wacken.FIELD: ARTIFACT})
        self.assertEqual(editorial.membership(archive, DAY), {})
        names = list(encyclopedia.archive_observations(archive, DAY))
        self.assertEqual(len(names), 2481)
        self.assertTrue(all(not row["performanceVerified"] for _, row in names))
        self.assertTrue(all(row["source"] == wacken.SOURCE for _, row in names))
        empty = {"schema": encyclopedia.ENCYCLOPEDIA, "artists": {},
                 "publicationAllowed": False, "approvalsProposed": 0}
        festivals = {"schema": 1, "festivals": []}
        first = encyclopedia.build(empty, festivals, DAY, archive=archive)
        second = encyclopedia.build(empty, festivals, DAY, archive=archive, prior=first)
        self.assertEqual(first, second)
        name = first["festivalNames"][encyclopedia.stable_name_key("Blind Guardian")]
        self.assertFalse(name["publicationAllowed"])
        self.assertFalse(name["identityAuthenticated"])
        self.assertNotIn("universeMembership", name)
        self.assertNotIn("futureConcertResearchEnabled", name)
        tasks = directory.historical_tasks(archive, DAY, {})
        self.assertGreater(len(tasks), 1400)
        plan = run([], [entry("Blind Guardian", "Q123")], archive=archive)
        self.assertEqual(len(plan["candidates"]), 1)
        self.assertTrue(plan["candidates"][0]["historicalNomination"])
        self.assertFalse(plan["admissionAllowed"])
        self.assertFalse(plan["eventPublicationAllowed"])

    def test_pinned_committed_source_rejects_mutation_and_worktree_substitution(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            def git(*args):
                return subprocess.check_output(["git", "-C", folder, *args], stderr=subprocess.STDOUT).decode().strip()
            def write(path, value):
                target = repo / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(json.dumps(value), encoding="utf-8")
            git("init", "-q")
            git("config", "user.email", "fixture@example.invalid")
            git("config", "user.name", "Offline fixture")
            write(storage.FESTIVAL_HISTORY_PATH, BASE)
            write(PATH, ARTIFACT)
            git("add", ".")
            git("commit", "-qm", "Pin artifact")
            pinned = git("rev-parse", "HEAD")
            modified = copy.deepcopy(ARTIFACT)
            modified["editions"][0]["lineup"].append("Injected artist")
            write(PATH, modified)
            result = planner.committed_archive(repo, pinned)
            self.assertEqual(result[wacken.FIELD], ARTIFACT)
            git("add", ".")
            git("commit", "-qm", "Alter artifact")
            with self.assertRaises(ValueError):
                planner.committed_archive(repo, git("rev-parse", "HEAD"))

    def test_artifact_cannot_be_promoted_to_publication(self):
        changed = copy.deepcopy(ARTIFACT)
        changed["publicationAllowed"] = True
        with self.assertRaises(ValueError):
            wacken.review_artifact(changed)


RECENT_PATH = storage.WACKEN_RECENT_HISTORICAL_RESEARCH_PATH
RECENT = json.loads((ROOT / RECENT_PATH).read_bytes())


class WackenRecentHistoricalResearchTests(unittest.TestCase):
    def test_recent_inventory_cancelled_and_date_correction(self):
        rows = wacken.review_recent_artifact(RECENT)
        self.assertEqual([r["startDate"][:4] for r in rows], ["2022", "2023", "2024", "2025", "2026"])
        self.assertEqual(rows[3]["startDate"], "2025-07-30")
        self.assertEqual(sum(len(r["lineup"]) for r in rows), 1046)
        self.assertEqual(len({encyclopedia.name_key(n) for row in rows for n in row["lineup"]}), 893)
        for source, row in zip(RECENT["editions"], rows):
            cancelled = {encyclopedia.name_key(n) for n in source["cancelledLabels"]}
            self.assertFalse(cancelled & {encyclopedia.name_key(n) for n in row["lineup"]})
        self.assertNotIn("Nothing More", rows[-1]["lineup"])

    def test_old_archive_unchanged_and_recent_research_only(self):
        archive = dict(BASE, **{wacken.FIELD: ARTIFACT, wacken.RECENT_FIELD: RECENT})
        old = dict(BASE, **{wacken.FIELD: ARTIFACT})
        prior = list(encyclopedia.archive_observations(old, DAY))
        combined = list(encyclopedia.archive_observations(archive, DAY))
        self.assertEqual(combined[:len(prior)], prior)
        self.assertEqual(len(combined), 2481 + 1046)
        self.assertEqual(editorial.membership(archive, DAY), {})
        self.assertTrue(all(not row["performanceVerified"] for _, row in combined))
        before_end = list(encyclopedia.archive_observations(archive, date(2026, 8, 1)))
        self.assertFalse(any(row["startDate"].startswith("2026") for _, row in before_end))
        with self.assertRaises(ValueError):
            list(encyclopedia.archive_observations(dict(BASE, **{wacken.RECENT_FIELD: RECENT}), DAY))

    def test_recent_pinned_git_artifact_and_tamper(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            def git(*args):
                return subprocess.check_output(["git", "-C", folder, *args], stderr=subprocess.STDOUT).decode().strip()
            def write(path, value):
                target = repo / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(json.dumps(value), encoding="utf-8")
            git("init", "-q")
            git("config", "user.email", "fixture@example.invalid")
            git("config", "user.name", "Offline fixture")
            write(storage.FESTIVAL_HISTORY_PATH, BASE)
            write(PATH, ARTIFACT)
            write(RECENT_PATH, RECENT)
            git("add", ".")
            git("commit", "-qm", "Pin both Wacken artifacts")
            pinned = git("rev-parse", "HEAD")
            modified = copy.deepcopy(RECENT)
            modified["editions"][4]["cancelledLabels"] = []
            write(RECENT_PATH, modified)
            result = planner.committed_archive(repo, pinned)
            self.assertEqual(result[wacken.FIELD], ARTIFACT)
            self.assertEqual(result[wacken.RECENT_FIELD], RECENT)
            self.assertEqual(len(list(encyclopedia.archive_observations(result, DAY))), 3527)
            git("add", ".")
            git("commit", "-qm", "Alter cancellation records")
            with self.assertRaises(ValueError):
                planner.committed_archive(repo, git("rev-parse", "HEAD"))
