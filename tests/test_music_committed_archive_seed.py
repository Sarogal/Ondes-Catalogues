"""Exercise the production CLI against a local Git fixture, with no network."""
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from automation.concerts.festival_music_encyclopedia import stable_name_key
from scripts import music_publisher_registry_git as storage

ROOT = Path(__file__).resolve().parents[1]
CYCLE = ROOT / "automation/concerts/wikidata_music_cycle.py"
WORKFLOW = ROOT / ".github/workflows/grossesondes-concerts-private-intake-on-public-runners.yml"


class CommittedArchiveSeedTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "public"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "user.name", "Offline fixture")
        self.write(self.repo / storage.FESTIVAL_HISTORY_PATH,
                   {"schema": 2, "knownFestivals": []})
        for path in (storage.MUSIC_HISTORY_PATH, storage.LICENSED_HELLFEST_PATH,
                     storage.LICENSED_HELLFEST_2010S_PATH, storage.LICENSED_HELLFEST_2020S_PATH,
                     storage.LICENSED_MOTOCULTOR_PATH, storage.LICENSED_MOTOCULTOR_ANNUAL_PATH,
                     storage.MANUAL_EDITORIAL_PROFILES_PATH, storage.MANUAL_EDITORIAL_ADMISSIONS_PATH,
                     storage.FESTIVAL_ARTIST_EVIDENCE_PATH):
            destination = self.repo / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / path, destination)
        self.git("add", ".")
        self.git("commit", "-qm", "Pin fixture archives")
        self.encyclopedia = self.root / "encyclopedia.json"
        self.festivals = self.root / "festivals.json"
        self.state = self.root / "state.json"
        self.write(self.encyclopedia, {"schema": "grossesondes.concert.artist-encyclopedia.v1",
                   "publicationAllowed": False, "approvalsProposed": 0, "artists": {}})
        self.write(self.festivals, {"schema": 1, "festivals": [
                   {"slug": "fixture-current", "lineup": ["Example Current"]}]})

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args],
                                       stderr=subprocess.STDOUT, timeout=15)

    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    def run_cycle(self, *args):
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        return subprocess.run([sys.executable, str(CYCLE), "--encyclopedia",
                               str(self.encyclopedia), "--festivals", str(self.festivals),
                               "--state", str(self.state), "--offline", *args],
                              cwd=self.root, env=env, capture_output=True, timeout=30)

    def test_committed_seed_reads_all_sources_not_worktree(self):
        old = self.run_cycle("--archive", str(self.repo / storage.FESTIVAL_HISTORY_PATH))
        self.assertEqual(old.returncode, 0, old.stderr.decode())
        original = json.loads(self.state.read_bytes())
        self.assertEqual(len(original["research"]["festivalNames"]), 1)
        # Worktree tampering must not substitute for the committed licensed data.
        self.write(self.repo / storage.LICENSED_HELLFEST_2010S_PATH, {})
        self.write(self.repo / storage.LICENSED_HELLFEST_2020S_PATH, {})
        self.write(self.repo / storage.LICENSED_MOTOCULTOR_PATH, {})
        self.write(self.repo / storage.LICENSED_MOTOCULTOR_ANNUAL_PATH, {})
        self.write(self.repo / storage.MANUAL_EDITORIAL_PROFILES_PATH, {})
        self.write(self.repo / storage.MANUAL_EDITORIAL_ADMISSIONS_PATH, {})
        self.write(self.repo / storage.FESTIVAL_ARTIST_EVIDENCE_PATH, {})
        result = self.run_cycle("--committed-archive-repo", str(self.repo))
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        updated = json.loads(self.state.read_bytes())
        names = updated["research"]["festivalNames"]
        facts = names[stable_name_key("Benediction")]["festivalArtistEvidence"]
        self.assertIn("Death Metal", {fact.get("genreLabel") for fact in facts})
        self.assertGreaterEqual(len(names), 1597)
        self.assertIn(stable_name_key("Example Current"), names)
        for name in ("UDDU", "CVLWR", "ParaVerse", "Minnesänger"):
            row = names[stable_name_key(name)]
            self.assertEqual(row["universeMembership"]["basis"], "manual_editorial_decision")
            self.assertTrue(row["futureConcertResearchEnabled"])
            self.assertFalse(row["publicationAllowed"])
            self.assertTrue(row["manualProfile"]["facts"])
            self.assertNotIn("archiveObservations", row)
        agnostic_profile = names[stable_name_key("Agnostic Front")]
        self.assertTrue(agnostic_profile["futureConcertResearchEnabled"])
        self.assertEqual(agnostic_profile["universeMembership"]["status"], "included")
        self.assertEqual(agnostic_profile["manualProfile"]["facts"]["genres"]["value"],
                         ["Hardcore punk", "New York hardcore"])
        self.assertFalse(agnostic_profile["publicationAllowed"])
        agnostic = names[stable_name_key("Agnostic Front")]["archiveObservations"]
        self.assertTrue({"https://fr.wikipedia.org/w/index.php?oldid=241631329",
                         "https://fr.wikipedia.org/w/index.php?oldid=241679087",
                         "https://fr.wikipedia.org/w/index.php?oldid=242136769"}
                        <= {r["source"] for r in agnostic})
        self.assertTrue(all(r["performanceVerified"] is False for r in agnostic))
        moto = names[stable_name_key("Hanabie.")]["archiveObservations"]
        self.assertIn("https://fr.wikipedia.org/w/index.php?oldid=239388857",
                      {r["source"] for r in moto})
        self.assertTrue(all(r["performanceVerified"] is False for r in moto))
        eye = names[stable_name_key("Eyehategod")]["archiveObservations"]
        moto_dates = {r["startDate"] for r in eye if r["source"] == "https://fr.wikipedia.org/w/index.php?oldid=239388857"}
        self.assertIn("2019-08-15", moto_dates)
        self.assertNotIn("2013-08-16", moto_dates)
        self.assertTrue(all(r["performanceVerified"] is False for r in eye))
        for key in ("pages", "nextGenreIndex", "notBefore", "successfulPages", "lastAttempt"):
            self.assertEqual(updated[key], original[key])
        self.assertFalse(updated["publicationAllowed"])
        self.assertEqual(updated["approvalsProposed"], 0)

    def test_invalid_committed_artifact_preserves_checkpoint(self):
        initial = self.run_cycle("--committed-archive-repo", str(self.repo))
        self.assertEqual(initial.returncode, 0, initial.stderr.decode())
        before = self.state.read_bytes()
        self.write(self.repo / storage.LICENSED_HELLFEST_2010S_PATH, {})
        self.git("add", ".")
        self.git("commit", "-qm", "Invalid archive")
        held = self.run_cycle("--committed-archive-repo", str(self.repo))
        self.assertNotEqual(held.returncode, 0)
        self.assertEqual(self.state.read_bytes(), before)

    def test_invalid_newest_artifact_preserves_checkpoint(self):
        initial = self.run_cycle("--committed-archive-repo", str(self.repo))
        self.assertEqual(initial.returncode, 0, initial.stderr.decode())
        before = self.state.read_bytes()
        self.write(self.repo / storage.LICENSED_HELLFEST_2020S_PATH, {})
        self.git("add", ".")
        self.git("commit", "-qm", "Invalid newest archive")
        held = self.run_cycle("--committed-archive-repo", str(self.repo))
        self.assertNotEqual(held.returncode, 0)
        self.assertEqual(self.state.read_bytes(), before)

    def test_invalid_motocultor_artifact_preserves_checkpoint(self):
        initial = self.run_cycle("--committed-archive-repo", str(self.repo))
        self.assertEqual(initial.returncode, 0, initial.stderr.decode())
        before = self.state.read_bytes()
        self.write(self.repo / storage.LICENSED_MOTOCULTOR_PATH, {})
        self.git("add", ".")
        self.git("commit", "-qm", "Invalid Motocultor archive")
        held = self.run_cycle("--committed-archive-repo", str(self.repo))
        self.assertNotEqual(held.returncode, 0)
        self.assertEqual(self.state.read_bytes(), before)

    def test_invalid_motocultor_annual_artifact_preserves_checkpoint(self):
        initial = self.run_cycle("--committed-archive-repo", str(self.repo))
        self.assertEqual(initial.returncode, 0, initial.stderr.decode())
        before = self.state.read_bytes()
        self.write(self.repo / storage.LICENSED_MOTOCULTOR_ANNUAL_PATH, {})
        self.git("add", ".")
        self.git("commit", "-qm", "Invalid annual Motocultor archive")
        held = self.run_cycle("--committed-archive-repo", str(self.repo))
        self.assertNotEqual(held.returncode, 0)
        self.assertEqual(self.state.read_bytes(), before)

    def test_invalid_manual_committed_artifact_preserves_checkpoint(self):
        initial = self.run_cycle("--committed-archive-repo", str(self.repo))
        self.assertEqual(initial.returncode, 0, initial.stderr.decode())
        before = self.state.read_bytes()
        self.write(self.repo / storage.MANUAL_EDITORIAL_ADMISSIONS_PATH, {})
        self.git("add", ".")
        self.git("commit", "-qm", "Invalid manual admissions")
        held = self.run_cycle("--committed-archive-repo", str(self.repo))
        self.assertNotEqual(held.returncode, 0)
        self.assertEqual(self.state.read_bytes(), before)

    def test_archive_modes_mutually_exclusive(self):
        result = self.run_cycle("--archive", str(self.repo / storage.FESTIVAL_HISTORY_PATH),
                                "--committed-archive-repo", str(self.repo))
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.state.exists())

    def test_trusted_workflow_uses_same_commit_archive_and_keeps_budget(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        step = source.split("id: music_common_research", 1)[1].split(
            "      - name: Indexer les mémoires musicales", 1)[0]
        self.assertIn("--committed-archive-repo public", step)
        self.assertNotIn("--archive public/docs/grossesondes/festival-history.json", step)
        self.assertIn('PYTHONPATH="$PWD/public', step)
        self.assertIn("network_args=(--offline)", step)
        self.assertIn('--limit 100 "${network_args[@]}"', step)
        self.assertIn("mémoire précédente conservée", step)
