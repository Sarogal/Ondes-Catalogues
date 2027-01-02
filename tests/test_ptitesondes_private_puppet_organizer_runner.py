"""Offline adversarial tests of private organizer history and refresh policy."""
from datetime import date
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
from ptitesondes_private_puppet_organizer_runner import run_private_cycle, FILENAME
from ptitesondes_private_puppet_organizer_research import research_batch
from test_ptitesondes_private_puppet_organizer_research import (
    DAY, MUNICIPAL, ORG, SOURCE, report, page, node, directory, memories,
)
from test_ptitesondes_private_puppet_venue_runner import write


def save_inputs(root, *reports):
    starts, qualification = memories(*reports)
    write(root / "puppet-start-memory.json", starts)
    write(root / "puppet-qualification-memory.json", qualification)


def rotator(html):
    callbacks = {"directory_fetch": Mock(return_value=directory()),
                 "municipal_read": Mock(return_value=(MUNICIPAL, html))}
    def rotate(starts, qualification, previous, today, **kwargs):
        return research_batch(starts, qualification, previous, today, **callbacks, **kwargs)
    return Mock(side_effect=rotate), callbacks


def advance(root, day, rotate):
    return run_private_cycle(root, day, execute_live=True, rotator=rotate)


class OrganizerRunnerTests(unittest.TestCase):
    def test_dry_without_io(self):
        rotate = Mock(side_effect=AssertionError("network"))
        self.assertEqual(run_private_cycle("/not-found", DAY, rotator=rotate)["status"],
                         "dry_run_no_network_or_writes")
        rotate.assert_not_called()

    def test_positive_persisted_reused_only_for_exact_claim(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            rotate, calls = rotator(page(node(), node(day=11)))
            out = advance(root, DAY, rotate)
            self.assertEqual(out["status"], "private_organizer_checkpoint_committed")
            path = root / FILENAME
            previous = json.loads(path.read_text())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(previous["sequence"], 1)
            self.assertNotIn(ORG, json.dumps(out))
            self.assertFalse(previous["organizer_verified"])
            out = advance(root, date(2027, 1, 3), rotate)
            self.assertEqual(out["puppet_organizer_recent_private_corroborations_reused"], 1)
            self.assertEqual(json.loads(path.read_text()), previous)
            save_inputs(root, report(), report(day=11, ref="b"*64))
            out = advance(root, date(2027, 1, 3), rotate)
            self.assertEqual(out["puppet_organizer_claims_attempted"], 1)
            self.assertEqual(out["puppet_organizer_remembered_claims"], 2)
            self.assertEqual(calls["municipal_read"].call_count, 2)

    def test_missing_role_does_not_create_permanent_hold_and_retries_daily(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            rotate, _ = rotator(page(node(organizer=None)))
            out = advance(root, DAY, rotate)
            self.assertEqual(out["puppet_organizer_active_historical_holds"], 0)
            advance(root, DAY, rotate)
            self.assertEqual(rotate.call_count, 1)
            good, _ = rotator(page(node()))
            advance(root, date(2027, 1, 3), good)
            out = advance(root, date(2027, 1, 4), good)
            self.assertEqual(out["puppet_organizer_recent_private_corroborations_reused"], 1)

    def test_adverse_or_explicit_conflict_sticky_even_after_positive(self):
        for html in (page(node(), node(eventStatus="EventCancelled")),
                     page(node(organizer="Autre association")),
                     page(node(), node(organizer="Autre"))):
            with TemporaryDirectory() as temp:
                root = Path(temp)
                save_inputs(root, report())
                good, _ = rotator(page(node()))
                advance(root, DAY, good)
                bad, _ = rotator(html)
                out = advance(root, date(2027, 1, 9), bad)
                self.assertEqual(out["puppet_organizer_active_historical_holds"], 1)
                advance(root, date(2027, 1, 10), good)
                out = advance(root, date(2027, 1, 11), good)
                self.assertEqual(out["puppet_organizer_active_historical_holds"], 1)
                self.assertEqual(out["puppet_organizer_recent_private_corroborations_reused"], 0)
                snap = json.loads((root / FILENAME).read_text())
                history = next(iter(snap["records"].values()))
                self.assertEqual(len(history), 3)
                self.assertIsNotNone(history[0]["evidence"])
                self.assertIsNotNone(history[2]["evidence"])

    def test_failed_refresh_does_not_erase_history_or_reuse_old_success(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            good, _ = rotator(page(node()))
            advance(root, DAY, good)
            bad, _ = rotator(page(node(), link=False))
            advance(root, date(2027, 1, 9), bad)
            out = advance(root, date(2027, 1, 9), bad)
            self.assertEqual(out["puppet_organizer_recent_private_corroborations_reused"], 0)
            self.assertEqual(bad.call_count, 1)
            history = next(iter(json.loads((root / FILENAME).read_text())["records"].values()))
            self.assertIsNotNone(history[0]["evidence"])
            self.assertIsNone(history[1]["evidence"])

    def test_same_day_of_show_refresh_even_inside_cooldown(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            good, _ = rotator(page(node()))
            advance(root, date(2027, 2, 8), good)
            advance(root, date(2027, 2, 10), good)
            self.assertEqual(good.call_count, 2)
            advance(root, date(2027, 2, 11), good)
            self.assertEqual(good.call_count, 2)

    def test_qualification_hold_excludes_no_loss_of_history(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            good, _ = rotator(page(node()))
            advance(root, DAY, good)
            path = root / FILENAME
            saved = path.read_bytes()
            save_inputs(root, report(), report(eventStatus="EventCancelled", ref="b"*64))
            out = advance(root, date(2027, 1, 3), good)
            self.assertEqual(out["puppet_organizer_research_candidates"], 0)
            self.assertEqual(out["puppet_organizer_recent_private_corroborations_reused"], 0)
            self.assertEqual(good.call_count, 1)
            self.assertEqual(saved, path.read_bytes())

    def test_conflict_retained_when_candidate_disappears(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            bad, _ = rotator(page(node(organizer="Autre")))
            advance(root, DAY, bad)
            save_inputs(root, report(), report(eventStatus="EventCancelled", ref="b"*64))
            out = advance(root, date(2027, 1, 3), bad)
            self.assertEqual(out["puppet_organizer_research_candidates"], 0)
            self.assertEqual(out["puppet_organizer_active_historical_holds"], 1)

    def test_concurrent_input_change_rejects_batch(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            good, _ = rotator(page(node()))
            def concurrent(*args, **kwargs):
                result = good(*args, **kwargs)
                save_inputs(root, report(), report(eventStatus="EventCancelled", ref="b"*64))
                return result
            with self.assertRaisesRegex(ValueError, "memories_changed"):
                advance(root, DAY, concurrent)
            self.assertFalse((root / FILENAME).exists())

    def test_forged_evidence_and_cursor_rejected(self):
        for mutation in ("evidence", "cursor", "flag"):
            with TemporaryDirectory() as temp:
                root = Path(temp)
                save_inputs(root, report())
                good, _ = rotator(page(node()))
                def forged(*args, **kwargs):
                    state, out = good(*args, **kwargs)
                    if mutation == "evidence":
                        out["private_results"][0]["private_organizer_corroboration"]["organizer_claim"] = "Autre"
                    elif mutation == "cursor":
                        state["sequence"] += 1
                    else:
                        out["private_results"][0]["organizer_verified"] = True
                    return state, out
                with self.assertRaises(ValueError):
                    advance(root, DAY, forged)
                self.assertFalse((root / FILENAME).exists())

    def test_failed_write_preserves_previous_and_releases_lock(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            good, _ = rotator(page(node()))
            advance(root, DAY, good)
            path = root / FILENAME
            saved = path.read_bytes()
            with patch("ptitesondes_private_puppet_organizer_runner.os.replace", side_effect=OSError("disk")):
                with self.assertRaises(OSError):
                    advance(root, date(2027, 1, 9), good)
            self.assertEqual(path.read_bytes(), saved)
            self.assertFalse((root / (FILENAME + ".lock")).exists())

    def test_insecure_history_and_gap_rejected_before_provider(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            good, _ = rotator(page(node()))
            advance(root, DAY, good)
            path = root / FILENAME
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                advance(root, date(2027, 1, 9), good)
            snapshot = json.loads(path.read_text())
            snapshot["sequence"] += 1
            write(path, snapshot)
            with self.assertRaises(ValueError):
                advance(root, date(2027, 1, 9), good)
            self.assertEqual(good.call_count, 1)


if __name__ == "__main__":
    unittest.main()
