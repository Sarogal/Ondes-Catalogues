"""Offline checks for the natural-slot bridge and isolated worker staging."""
from datetime import date
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
from ptitesondes_private_puppet_cycle import run_cycle, INPUTS, WORKERS
from test_ptitesondes_private_puppet_organizer_runner import save_inputs, rotator as organizer_rotator
from test_ptitesondes_private_puppet_organizer_research import DAY, ORG, report, node, page
from test_ptitesondes_private_puppet_venue_runner import rotator as venue_rotator


def fixture_execute(args, **kwargs):
    stage = Path(args[args.index("--private-research-root") + 1])
    assert stage.stat().st_mode & 0o777 == 0o700
    for name in INPUTS:
        assert (stage / name).stat().st_mode & 0o777 == 0o600
    assert "--limit" in args and args[args.index("--limit") + 1] == "1"
    assert "PRIVATE_WRITE_TOKEN" not in kwargs["env"]
    assert "OPENAGENDA_READ_KEY" not in kwargs["env"]
    assert kwargs["stderr"] == subprocess.DEVNULL
    name, module, timeout = next(w for w in WORKERS if Path(args[1]).name == Path(w[1].__file__).name)
    assert kwargs["timeout"] == timeout
    rotate = venue_rotator()[0] if name == "venue" else organizer_rotator(page(node()))[0]
    day = date.fromisoformat(args[args.index("--day") + 1])
    out = module.run_private_cycle(stage, day, execute_live=True, rotator=rotate, limit=1)
    return subprocess.CompletedProcess(args, 0, json.dumps(out).encode())


class PuppetNaturalCycleTests(unittest.TestCase):
    def test_dry_even_missing_root(self):
        execute = Mock(side_effect=AssertionError("no worker"))
        self.assertEqual(run_cycle("/missing", DAY, execute=execute)["status"],
                         "dry_run_no_network_or_writes")
        execute.assert_not_called()

    def test_git_modes_stage_securely_and_keep_both_checkpoints(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            root.chmod(0o755)
            save_inputs(root, report())
            for key in INPUTS:
                (root / key).chmod(0o644)
            execute = Mock(side_effect=fixture_execute)
            with patch.dict("os.environ", {"PRIVATE_WRITE_TOKEN": "secret", "OPENAGENDA_READ_KEY": "secret"}):
                result = run_cycle(root, DAY, execute_live=True, execute=execute)
            self.assertEqual(execute.call_count, 2)
            self.assertEqual(result["venue"]["status"], "private_venue_checkpoint_committed")
            self.assertEqual(result["organizer"]["status"], "private_organizer_checkpoint_committed")
            self.assertNotIn(ORG, json.dumps(result))
            self.assertEqual(result["public_writes"], 0)
            for _, module, _ in WORKERS:
                path = root / module.FILENAME
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertFalse(Path(execute.call_args_list[0].args[0][3]).exists())
                path.chmod(0o644)  # Simulate fresh Git checkout next day.
            out = run_cycle(root, date(2027, 1, 3), execute_live=True, execute=execute)
            self.assertEqual(out["venue"]["puppet_venue_recent_private_evidence_reused"], 1)
            self.assertEqual(out["organizer"]["puppet_organizer_recent_private_corroborations_reused"], 1)
            self.assertFalse((root / ".puppet-cycle.lock").exists())

    def test_timeout_does_not_prevent_other_worker_or_overwrite_old_checkpoint(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            run_cycle(root, DAY, execute_live=True, execute=fixture_execute)
            old = (root / WORKERS[0][1].FILENAME).read_bytes()
            def timeout_venue(args, **kw):
                if "venue_runner" in args[1]:
                    # Simulate a partially written stage, never move to actual state.
                    (Path(args[3]) / WORKERS[0][1].FILENAME).write_text("bad")
                    raise subprocess.TimeoutExpired(args, kw["timeout"])
                return fixture_execute(args, **kw)
            out = run_cycle(root, date(2027, 1, 9), execute_live=True, execute=timeout_venue)
            self.assertEqual(out["venue"]["status"], "worker_time_budget")
            self.assertEqual(out["organizer"]["status"], "private_organizer_checkpoint_committed")
            self.assertEqual((root / WORKERS[0][1].FILENAME).read_bytes(), old)

    def test_worker_failure_isolated_and_private_stdout_not_leaked(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            def fail_venue(args, **kw):
                if "venue_runner" in args[1]:
                    return subprocess.CompletedProcess(args, 1, b'private URL')
                return fixture_execute(args, **kw)
            out = run_cycle(root, DAY, execute_live=True, execute=fail_venue)
            self.assertEqual(out["venue"]["status"], "worker_failed")
            self.assertEqual(out["organizer"]["status"], "private_organizer_checkpoint_committed")
            self.assertNotIn("private URL", json.dumps(out))

    def test_symlink_or_missing_memory_prevents_providers(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            execute = Mock(side_effect=AssertionError("no worker"))
            out = run_cycle(root, DAY, execute_live=True, execute=execute)
            self.assertEqual(out["venue"]["status"], "no_private_discovery_memory")
            save_inputs(root, report())
            path = root / "puppet-start-memory.json"
            path.unlink()
            path.symlink_to(root / "puppet-qualification-memory.json")
            out = run_cycle(root, DAY, execute_live=True, execute=execute)
            self.assertEqual(out["organizer"]["status"], "worker_refused_private_state")
            execute.assert_not_called()

    def test_concurrent_change_refuses_checkpoint(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            def concurrent(args, **kwargs):
                result = fixture_execute(args, **kwargs)
                if "venue_runner" in args[1]:
                    save_inputs(root, report(), report(eventStatus="EventCancelled", ref="b"*64))
                return result
            out = run_cycle(root, DAY, execute_live=True, execute=concurrent)
            self.assertEqual(out["venue"]["status"], "private_inputs_changed")
            self.assertFalse((root / WORKERS[0][1].FILENAME).exists())

    def test_rejects_forged_admission_and_corrupted_checkpoint(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save_inputs(root, report())
            def forged(args, **kw):
                result = fixture_execute(args, **kw)
                if "venue_runner" in args[1]:
                    data = json.loads(result.stdout)
                    data["publication_ready"] = True
                    result.stdout = json.dumps(data).encode()
                else:
                    (Path(args[3]) / WORKERS[1][1].FILENAME).write_text('{"bad": true}')
                return result
            out = run_cycle(root, DAY, execute_live=True, execute=forged)
            for name, module, _ in WORKERS:
                self.assertEqual(out[name]["status"], "worker_refused_private_state")
                self.assertFalse((root / module.FILENAME).exists())

    def test_workflow_only_natural_slot_after_primary_commit(self):
        text = (ROOT / ".github/workflows/ptitesondes-private-intake-on-public-runners.yml").read_text()
        gate = 'if [[ "$NATIONAL_RESEARCH_OK" == "true" && "$RUN_EVENT" == "schedule" && "$RUN_MODE" == "write" && "$REVIEW_CRON" == "17 10 * * *" ]]; then'
        self.assertEqual(text.count(gate), 1)
        self.assertEqual(text.count("python public/scripts/ptitesondes_private_puppet_cycle.py"), 1)
        self.assertLess(text.index("push_private 'data(ptitesondes): collecter"), text.index(gate))
        self.assertLess(text.index(gate), text.index("python public/scripts/ptitesondes_private_puppet_cycle.py"))
        self.assertEqual(sum(line.strip().startswith("- cron:") for line in text.splitlines()), 5)


if __name__ == "__main__":
    unittest.main()
