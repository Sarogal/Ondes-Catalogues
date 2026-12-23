"""Private preview receipt, correction priority and actual Git commit guard."""
import copy
import datetime as dt
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from automation.concerts import approval_preflight
from scripts import music_private_intake_finalize as finalizer
from scripts import music_publisher_registry_git as storage
import test_music_private_intake_context as fixture
import test_music_publisher_encyclopedia_event_replay as replay


class PrivateFinalizeTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.RunnerContextTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.snapshot = self.f.load()
        self.live, self.code = self.f.live, self.f.code
        self.original = self.f.f.f.original
        self.selected = self.f.f.f.proposed
        self.ledger = self.live / finalizer.LEDGER
        self.report = self.live / finalizer.REPORT
        self.report.parent.mkdir(parents=True, exist_ok=True)
        self.selection = self.f.root / "selected.json"
        # Run the genuine preflight, not a fabricated positive receipt.
        class FixedDatetime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls.combine(replay.TODAY, dt.time(12), tzinfo=tz)
        proposed = self.f.root / "proposal.json"
        proposed.write_text(json.dumps(self.selected))
        argv = ["preflight", "--before", str(self.ledger), "--candidate", str(proposed),
                "--reference", str(self.code / "docs/grossesondes/concerts-reference.json"),
                "--catalogue", str(self.code / "docs/grossesondes/concerts.json"),
                "--report", str(self.report), "--music-public-checkout", str(self.f.public),
                "--music-private-checkout", str(self.f.private),
                "--music-selected-output", str(self.selection)]
        with patch.dict("os.environ", fixture.ENV), patch("sys.argv", argv), \
                patch.object(approval_preflight, "ROOT", self.code), \
                patch.object(approval_preflight.dt, "datetime", FixedDatetime):
            approval_preflight.main()
        self.assertEqual(self.read_ledger(), self.original)
        self.assertFalse(json.loads(self.report.read_text())["applied"])

    def read_ledger(self):
        return json.loads(self.ledger.read_text())

    def finalize(self):
        return finalizer.finalize(self.snapshot, code=self.code, live=self.live,
                                  selection=self.selection, today=replay.TODAY)

    def commit(self):
        subprocess.run(["git", "-C", str(self.live), "add", "."], check=True,
                       capture_output=True)
        subprocess.run(["git", "-C", str(self.live), "commit", "-m", "private review"],
                       check=True, capture_output=True)

    def guard(self):
        finalizer.before_push(self.snapshot, code=self.code, live=self.live,
                              today=replay.TODAY)

    def test_exact_selection_applied_and_real_commit_verified(self):
        self.assertTrue(self.finalize())
        self.assertEqual(self.read_ledger(), self.selected)
        self.assertEqual(self.snapshot.read_approvals(), self.original)
        self.commit()
        self.guard()

    def test_correction_precedes_new_approvals_without_overwrite(self):
        corrected = copy.deepcopy(self.original)
        corrected["lineupCorrections"] = [{"fixture": "previously preflighted"}]
        self.ledger.write_text(json.dumps(corrected))
        self.assertFalse(self.finalize())
        self.assertEqual(self.read_ledger(), corrected)
        self.assertTrue(json.loads(self.report.read_text())["musicDeferredForCorrections"])
        self.assertFalse(json.loads(self.report.read_text())["applied"])
        self.commit()
        finalizer.before_push(self.snapshot, code=self.code, live=self.live,
                              today=replay.TODAY, deferred_selection=self.selection)

    def test_correction_route_cannot_smuggle_new_approval(self):
        corrected = copy.deepcopy(self.original)
        corrected["lineupCorrections"] = [{"fixture": "previously preflighted"}]
        self.ledger.write_text(json.dumps(corrected))
        self.assertFalse(self.finalize())
        corrected["approvals"] = self.selected["approvals"]
        self.ledger.write_text(json.dumps(corrected))
        self.commit()
        with self.assertRaises(ValueError):
            finalizer.before_push(self.snapshot, code=self.code, live=self.live,
                                  today=replay.TODAY, deferred_selection=self.selection)

    def test_unexpected_mutation_and_wrong_digest_refused(self):
        bad = copy.deepcopy(self.original)
        bad["newMetadata"] = True
        self.ledger.write_text(json.dumps(bad))
        with self.assertRaises(ValueError):
            self.finalize()
        self.assertEqual(self.read_ledger(), bad)
        self.ledger.write_text(json.dumps(self.original))
        self.selection.write_text(json.dumps(self.original))
        with self.assertRaises(ValueError):
            self.finalize()
        self.assertEqual(self.read_ledger(), self.original)

    def test_guard_detects_ledger_tampering_in_actual_commit(self):
        self.assertTrue(self.finalize())
        self.ledger.write_text(json.dumps(self.original))
        self.commit()
        with self.assertRaises(ValueError):
            self.guard()

    def test_guard_refuses_private_revision_change_even_after_commit(self):
        self.assertTrue(self.finalize())
        self.commit()
        self.f.f.git.priv.put("changed.json", {"revocation": True})
        self.f.f.git.priv.commit()
        with self.assertRaises(ValueError):
            self.guard()


class WorkflowWiringTests(unittest.TestCase):
    def test_existing_schedule_and_budget_and_no_authenticated_rebase(self):
        wf = (finalizer.ROOT / ".github/workflows/"
              "grossesondes-concerts-private-intake-on-public-runners.yml").read_text()
        # Separate expressions identify each nominal slot even if a runner starts late.
        schedule = [line.strip() for line in wf.splitlines() if line.strip().startswith("- cron:")]
        self.assertEqual(schedule, ["- cron: '18 7 * * *'", "- cron: '11 13 * * *'",
                                    "- cron: '11 20 * * *'"])
        self.assertIn('PLANNED_CRON: ${{ github.event.schedule }}', wf)
        self.assertEqual(wf.count("SCAN_SLOT="), 1)
        self.assertEqual(wf.count("--scan-slot \"$SCAN_SLOT\" --limit 64 --max-seconds 240"), 1)
        self.assertIn("--music-selected-output", wf)
        self.assertIn("elif [ \"$GROSSES_ONDES_CONCERTS_AUTOREVIEW\" = \"enabled\" ]; then", wf)
        self.assertLess(wf.index("Prévalider le retrait des identités"), wf.index("id: music_finalize"))
        self.assertIn("steps.music_mode.outputs.active == 'true'", wf)
        step = wf.split("name: Conserver uniquement le registre et les revues", 1)[1]
        self.assertLess(step.index("before-push"), step.index("git push origin HEAD:main"))
        self.assertIn('if [ "$AUTH_LEDGER_CHANGE" = true ] || [ "$attempt" -ge 3 ]; then', step)
        self.assertLess(step.index('if [ "$AUTH_LEDGER_CHANGE" = true ] ||'),
                        step.index("rebase --no-autostash"))


if __name__ == "__main__":
    unittest.main()
