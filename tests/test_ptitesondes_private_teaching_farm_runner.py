"""Private checkpoint tests; synthetic providers and temporary directory only."""
from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from test_ptitesondes_datatourisme_place_research_handoff import observe, poi, public
import test_ptitesondes_private_teaching_farm_rotation as farm_fixture
from ptitesondes_private_teaching_farm_rotation import research_batch
from ptitesondes_private_teaching_farm_runner import run_private_cycle, FILENAME

DAY = date(2027, 1, 2)


class FarmRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.path = self.directory / FILENAME
        self.fixture = farm_fixture.FarmRotationTests()
        self.fixture.setUp()
        self.memory = observe([poi()])
        self.fail = False

    def rotator(self, memory, public_places, cursor, today, **kwargs):
        def read(url):
            if self.fail:
                return "<main>Fermeture définitive</main>"
            return self.fixture.page(url)
        return research_batch(memory, public_places, cursor, today,
                              osm_fetch=self.fixture.osm, page_read=read,
                              admin_fetch=self.fixture.admin, **kwargs)

    def cycle(self, **kw):
        options = dict(execute_live=True, rotator=self.rotator, limit=1)
        options.update(kw)
        return run_private_cycle(self.memory, public(), self.directory,
                                 options.pop("today", DAY), **options)

    def snapshot(self):
        return json.loads(self.path.read_text())

    def test_dry_run_no_network_or_write(self):
        result = self.cycle(execute_live=False)
        self.assertEqual(result["status"], "dry_run_no_network_or_writes")
        self.assertEqual(list(self.directory.iterdir()), [])
        self.assertEqual(self.fixture.calls, [])

    def test_atomic_cross_day_resume_and_proof_retention(self):
        first = self.cycle()
        self.assertEqual(first["latest_positive"], 1)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        previous = self.snapshot()
        self.fail = True
        result = self.cycle(today=date(2027, 1, 3))
        self.assertEqual(result["historical_positive_only"], 1)
        self.assertEqual(result["latest_positive"], 0)
        state = self.snapshot()
        self.assertEqual(state["cursor"]["sequence"], 2)
        entry = next(iter(state["records"].values()))
        self.assertIsNone(entry["latest"]["evidence"])
        self.assertEqual(entry["last_positive"], next(iter(previous["records"].values()))["latest"])
        self.assertNotIn("Ferme", json.dumps(result))
        self.assertFalse(result["publication_ready"])

    def test_source_revision_cannot_inherit_old_proof(self):
        self.cycle()
        self.memory = observe([poi(lastUpdate="2027-01-02")], self.memory)
        self.fail = True
        result = self.cycle()
        self.assertEqual(result["historical_positive_only"], 0)
        self.assertEqual(len(self.snapshot()["records"]), 1)

    def test_obsolete_source_is_pruned(self):
        self.cycle()
        self.memory = observe([poi(isObsolete=True)], self.memory)
        result = self.cycle()
        self.assertEqual(result["remembered_candidates"], 0)
        self.assertEqual(self.snapshot()["records"], {})

    def test_failed_replace_leaves_previous_checkpoint(self):
        self.cycle()
        raw = self.path.read_bytes()
        with patch("ptitesondes_private_teaching_farm_runner.os.replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.cycle()
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual(list(self.directory.iterdir()), [self.path])

    def test_corrupt_state_fails_before_network(self):
        self.cycle()
        data = self.snapshot()
        data["public_eligible"] = True
        self.path.write_text(json.dumps(data))
        count = len(self.fixture.calls)
        with self.assertRaises(ValueError):
            self.cycle()
        self.assertEqual(len(self.fixture.calls), count)

    def test_cursor_without_result_refused(self):
        self.cycle()
        raw = self.path.read_bytes()
        def invalid(*args, **kwargs):
            cursor, report = self.rotator(*args, **kwargs)
            report["results"] = []
            return cursor, report
        with self.assertRaises(ValueError):
            self.cycle(rotator=invalid)
        self.assertEqual(self.path.read_bytes(), raw)

    def test_lock_and_symlink_refused(self):
        lock = self.directory / (FILENAME + ".lock")
        lock.write_text("held")
        with self.assertRaises(FileExistsError):
            self.cycle()
        lock.unlink()
        target = self.directory / "outside.json"
        target.write_text("safe")
        self.path.symlink_to(target)
        with self.assertRaises(ValueError):
            self.cycle()
        self.assertEqual(target.read_text(), "safe")

    def test_insecure_directory_and_clock_regression_refused(self):
        self.cycle(today=date(2027, 1, 3))
        with self.assertRaises(ValueError):
            self.cycle()
        self.directory.chmod(0o755)
        with self.assertRaises(ValueError):
            self.cycle()
        self.directory.chmod(0o700)


if __name__ == "__main__":
    unittest.main()
