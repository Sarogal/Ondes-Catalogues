"""Obscene Extreme archive: immutable provenance and independently gated musical admission."""
import copy
from datetime import date
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from automation.concerts import festival_music_encyclopedia as encyclopedia
from automation.concerts import music_editorial_profiles as editorial
from automation.concerts import music_obscene_extreme_historical_nominations as obscene
from automation.concerts import open_world_wikidata as directory
from scripts import music_publisher_registry_git as storage
from scripts import music_targeted_admission_plan as planner
from test_music_targeted_admission_plan import entry, run

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 12, 28)
PATH = storage.OBSCENE_EXTREME_HISTORICAL_RESEARCH_PATH
ARTIFACT = json.loads((ROOT / PATH).read_bytes())
BASE = {"schema": 2, "knownFestivals": []}


class ObsceneExtremeHistoricalResearchTests(unittest.TestCase):
    def test_inventory_and_holds(self):
        rows = obscene.review_artifact(ARTIFACT)
        self.assertEqual(len(rows), 27)
        self.assertEqual(sum(len(row["lineup"]) for row in rows), 1337)
        self.assertEqual(len({encyclopedia.name_key(n) for row in rows for n in row["lineup"]}), 943)
        self.assertEqual(tuple(int(r["startDate"][:4]) for r in rows), obscene.YEARS)
        names = {encyclopedia.name_key(n) for row in rows for n in row["lineup"]}
        self.assertIn("gride", names)
        self.assertNotIn("aggression", names)
        self.assertNotIn("???", names)
        self.assertNotIn("freak show", names)
        self.assertEqual(next(r for r in rows if r["startDate"].startswith("2001"))["endDate"], "2001-07-07")
        first = next(r for r in rows if r["startDate"].startswith("1999"))
        self.assertNotIn("AGATHOCLES", first["lineup"]) # ambiguous composite tour row held
        self.assertEqual(sum(r["unmatchedSecondaryLabels"] for r in ARTIFACT["editions"]), 386)
        self.assertFalse({2020} & set(obscene.YEARS))

    def test_music_admission_and_independent_nomination(self):
        archive = dict(BASE, **{obscene.FIELD: ARTIFACT})
        self.assertEqual(len(editorial.membership(archive, DAY)), 943)
        observations = list(encyclopedia.archive_observations(archive, DAY))
        self.assertEqual(len(observations), 1337)
        self.assertTrue(all(row["source"] == obscene.SOURCE and not row["performanceVerified"]
                            for _, row in observations))
        self.assertFalse(any(row["startDate"].startswith("2026") for _, row in
                             encyclopedia.archive_observations(archive, date(2026, 7, 5))))
        empty = {"schema": encyclopedia.ENCYCLOPEDIA, "artists": {},
                 "publicationAllowed": False, "approvalsProposed": 0}
        festivals = {"schema": 1, "festivals": []}
        first = encyclopedia.build(empty, festivals, DAY, archive=archive)
        self.assertEqual(first, encyclopedia.build(empty, festivals, DAY, archive=archive, prior=first))
        name = first["festivalNames"][encyclopedia.stable_name_key("Gride")]
        self.assertEqual(name["universeMembership"], {
            "status": "included", "basis": "validated_festival_archives",
            "festivals": ["obscene-extreme"]})
        self.assertTrue(name["futureConcertResearchEnabled"])
        self.assertFalse(name["identityAuthenticated"])
        self.assertFalse(name["genreAuthenticated"])
        self.assertFalse(name["concertVerified"])
        self.assertFalse(name["publicationAllowed"])
        self.assertGreater(len(directory.historical_tasks(archive, DAY, {})), 900)
        plan = run([], [entry("Gride", "Q123")], archive=archive)
        self.assertTrue(plan["candidates"][0]["historicalNomination"])
        self.assertFalse(plan["admissionAllowed"])
        self.assertFalse(plan["eventPublicationAllowed"])

    def test_committed_independent_from_wacken_and_tamper(self):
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
            git("commit", "-qm", "Pin independent Obscene Extreme artifact")
            pinned = git("rev-parse", "HEAD")
            modified = copy.deepcopy(ARTIFACT)
            modified["editions"][0]["lineup"].append("Injected artist")
            write(PATH, modified)
            result = planner.committed_archive(repo, pinned)
            self.assertEqual(result[obscene.FIELD], ARTIFACT)
            self.assertEqual(len(list(encyclopedia.archive_observations(result, DAY))), 1337)
            git("add", ".")
            git("commit", "-qm", "Alter artist labels")
            with self.assertRaises(ValueError):
                planner.committed_archive(repo, git("rev-parse", "HEAD"))

    def test_authority_cannot_be_promoted(self):
        changed = copy.deepcopy(ARTIFACT)
        changed["publicationAllowed"] = True
        with self.assertRaises(ValueError):
            obscene.review_artifact(changed)
