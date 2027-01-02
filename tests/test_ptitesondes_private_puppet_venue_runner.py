"""Private atomic venue research, cooldown, and immutable historical diagnostics."""
from datetime import date
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
from ptitesondes_private_puppet_venue_runner import (
    run_private_cycle, FILENAME,
)
from ptitesondes_private_puppet_venue_research import research_batch
from test_ptitesondes_private_puppet_venue_research import (
    DAY, MUNICIPAL, SOURCE, POINT, report, memories, municipal_html, ban, directory, osm,
)


def write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    path.chmod(0o600)


def save_inputs(root, *reports):
    starts, qualification = memories(*reports)
    write(root / "puppet-start-memory.json", starts)
    write(root / "puppet-qualification-memory.json", qualification)


def rotator(**overrides):
    callbacks = {"directory_fetch": Mock(return_value=directory()),
                 "municipal_read": Mock(return_value=(MUNICIPAL, municipal_html())),
                 "ign_fetch": Mock(side_effect=ban), "osm_fetch": Mock(return_value=osm())}
    callbacks.update(overrides)
    def rotate(starts, qualification, previous, today, **kwargs):
        return research_batch(starts, qualification, previous, today, **callbacks, **kwargs)
    return Mock(side_effect=rotate), callbacks


def later_ban(candidate):
    value = ban(candidate)
    value["features"][0]["geometry"]["coordinates"] = [POINT[1] + .02, POINT[0]]
    return value


class PuppetVenueRunnerTests(unittest.TestCase):
    def test_dry_run_without_directory_or_provider(self):
        rotate = Mock(side_effect=AssertionError("no live research"))
        out = run_private_cycle("/not-found", DAY, rotator=rotate)
        self.assertEqual(out["status"], "dry_run_no_network_or_writes")
        rotate.assert_not_called()

    def test_positive_commits_and_is_reused_without_network_for_new_show(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            rotate, calls = rotator()
            out = run_private_cycle(root, DAY, execute_live=True, rotator=rotate)
            self.assertEqual(out["puppet_venue_groups_attempted"], 1)
            self.assertEqual(out["status"], "private_venue_checkpoint_committed")
            path = root / FILENAME
            snapshot = json.loads(path.read_text())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(snapshot["sequence"], 1)
            self.assertFalse(snapshot["event_location_verified"])
            self.assertNotIn("Théâtre Exemple", json.dumps(out))
            save_inputs(root, report(), report(source=SOURCE + "/autre"))
            no_call = Mock(side_effect=AssertionError("fresh venue evidence"))
            out = run_private_cycle(root, date(2027, 1, 3), execute_live=True, rotator=no_call)
            self.assertEqual(out["puppet_venue_recent_private_evidence_reused"], 1)
            self.assertEqual(out["puppet_venue_research_start_claims"], 2)
            self.assertEqual(json.loads(path.read_text()), snapshot)
            no_call.assert_not_called()
            calls["ign_fetch"].assert_called_once()

    def test_failed_probe_waits_until_next_day_then_retries(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            rotate, _ = rotator(osm_fetch=Mock(return_value={"elements": []}))
            run_private_cycle(root, DAY, execute_live=True, rotator=rotate)
            run_private_cycle(root, DAY, execute_live=True, rotator=rotate)
            self.assertEqual(rotate.call_count, 1)
            run_private_cycle(root, date(2027, 1, 3), execute_live=True, rotator=rotate)
            self.assertEqual(rotate.call_count, 2)
            snapshot = json.loads((root / FILENAME).read_text())
            self.assertEqual(snapshot["sequence"], 2)
            self.assertEqual(len(next(iter(snapshot["records"].values()))["observations"]), 2)

    def test_old_positive_is_not_erased_by_failed_refresh(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            rotate, _ = rotator()
            run_private_cycle(root, DAY, execute_live=True, rotator=rotate)
            fail, _ = rotator(osm_fetch=Mock(return_value={"elements": []}))
            out = run_private_cycle(root, date(2027, 2, 1), execute_live=True, rotator=fail)
            self.assertEqual(out["puppet_venue_groups_attempted"], 1)
            row = next(iter(json.loads((root / FILENAME).read_text())["records"].values()))
            self.assertEqual(row["observations"][0]["evidence"]["lat"], POINT[0])
            self.assertIsNone(row["observations"][1]["evidence"])
            self.assertEqual(out["puppet_venue_recent_private_evidence_reused"], 0)

    def test_changed_coordinates_create_sticky_conflict(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            rotate, _ = rotator()
            run_private_cycle(root, DAY, execute_live=True, rotator=rotate)
            different, _ = rotator(ign_fetch=Mock(side_effect=later_ban))
            out = run_private_cycle(root, date(2027, 2, 1), execute_live=True, rotator=different)
            self.assertEqual(out["puppet_venue_active_coordinate_conflicts"], 1)
            out = run_private_cycle(root, date(2027, 2, 2), execute_live=True, rotator=rotate)
            self.assertEqual(out["puppet_venue_active_coordinate_conflicts"], 1)
            self.assertEqual(out["puppet_venue_recent_private_evidence_reused"], 0)
            self.assertEqual(out["puppet_venue_groups_attempted"], 0)

    def test_new_hold_removes_candidate_keeps_history(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            rotate, _ = rotator()
            run_private_cycle(root, DAY, execute_live=True, rotator=rotate)
            path = root / FILENAME
            saved = path.read_bytes()
            save_inputs(root, report(), report(status="EventCancelled"))
            out = run_private_cycle(root, date(2027, 1, 3), execute_live=True, rotator=rotate)
            self.assertEqual(out["puppet_venue_research_groups"], 0)
            self.assertEqual(out["puppet_venue_recent_private_evidence_reused"], 0)
            self.assertEqual(rotate.call_count, 1)
            self.assertEqual(path.read_bytes(), saved)

    def test_failed_checkpoint_write_keeps_previous_file_and_releases_lock(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            rotate, _ = rotator()
            run_private_cycle(root, DAY, execute_live=True, rotator=rotate)
            path = root / FILENAME
            saved = path.read_bytes()
            with patch("ptitesondes_private_puppet_venue_runner.os.replace", side_effect=OSError("disk")):
                with self.assertRaises(OSError):
                    run_private_cycle(root, date(2027, 2, 1), execute_live=True, rotator=rotate)
            self.assertEqual(path.read_bytes(), saved)
            self.assertFalse((root / (FILENAME + ".lock")).exists())

    def test_concurrent_memory_update_does_not_commit_batch(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            rotate, _ = rotator()
            def concurrent(*args, **kwargs):
                result = rotate(*args, **kwargs)
                save_inputs(root, report(), report(status="EventCancelled"))
                return result
            with self.assertRaisesRegex(ValueError, "memories_changed"):
                run_private_cycle(root, DAY, execute_live=True, rotator=concurrent)
            self.assertFalse((root / FILENAME).exists())

    def test_forged_result_and_lock_are_rejected(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            rotate, _ = rotator()
            def forged(*args, **kwargs):
                state, out = rotate(*args, **kwargs)
                out["private_results"][0]["event_location_verified"] = True
                return state, out
            with self.assertRaises(ValueError):
                run_private_cycle(root, DAY, execute_live=True, rotator=forged)
            self.assertFalse((root / FILENAME).exists())
            lock = root / (FILENAME + ".lock")
            lock.touch()
            with self.assertRaises(FileExistsError):
                run_private_cycle(root, DAY, execute_live=True, rotator=rotate)
            self.assertTrue(lock.exists())

    def test_insecure_file_or_forged_history_rejected_before_provider(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            rotate, _ = rotator()
            (root / "puppet-start-memory.json").chmod(0o644)
            with self.assertRaises(ValueError):
                run_private_cycle(root, DAY, execute_live=True, rotator=rotate)
            rotate.assert_not_called()
            (root / "puppet-start-memory.json").chmod(0o600)
            run_private_cycle(root, DAY, execute_live=True, rotator=rotate)
            path = root / FILENAME
            snapshot = json.loads(path.read_text())
            snapshot["sequence"] += 1
            write(path, snapshot)
            with self.assertRaises(ValueError):
                run_private_cycle(root, DAY, execute_live=True, rotator=rotate)
            self.assertEqual(rotate.call_count, 1)


if __name__ == "__main__":
    unittest.main()
