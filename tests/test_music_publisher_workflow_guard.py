"""Authenticated Publisher gating, no GitHub token or production runner."""
import json
import io
from contextlib import redirect_stderr
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import music_publisher_workflow_guard as guard


ENV = {"CLOUD_ENABLED": "enabled",
       "GROSSES_ONDES_CONCERTS_MUSIC_PUBLISH": "enabled",
       "GROSSES_ONDES_INTAKE_READ_TOKEN": "fixture-token"}


def git(repo, *args, env=None):
    return subprocess.run(["git", "-C", str(repo), *args], env=env,
                          check=True, capture_output=True, text=True).stdout.strip()


class WorkflowGuardTests(unittest.TestCase):
    def test_git_header_matches_exact_private_url_not_public(self):
        with patch.dict(os.environ, ENV):
            env = guard.authorized_environment()
            with tempfile.TemporaryDirectory() as repo:
                self.assertTrue(git(repo, "config", "--get-urlmatch", "http.extraheader",
                                    guard.ORIGIN, env=env).startswith("AUTHORIZATION: basic "))
                with self.assertRaises(subprocess.CalledProcessError):
                    git(repo, "config", "--get-urlmatch", "http.extraheader",
                        "https://github.com/Sarogal/Ondes-Catalogues.git", env=env)
        for key in ENV:
            with self.subTest(key=key), patch.dict(os.environ, {**ENV, key: ""}):
                with self.assertRaises(ValueError):
                    guard.authorized_environment()

    def test_private_clone_sparse_and_stale_receipt_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            origin, writer = root / "origin.git", root / "writer"
            git(root, "init", "--bare", "--initial-branch=main", str(origin))
            git(root, "clone", str(origin), str(writer))
            git(writer, "config", "user.name", "Test")
            git(writer, "config", "user.email", "test@example.invalid")
            for path in (*guard.PATHS, "private-unrelated.json"):
                target = writer / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("{}\n")
            git(writer, "add", ".")
            git(writer, "commit", "-m", "private base")
            git(writer, "push", "origin", "main")
            base = git(writer, "rev-parse", "HEAD")
            public_base = "a" * 40
            with patch.dict(os.environ, {**ENV, "RUNNER_TEMP": tmp}), \
                    patch.object(guard, "ORIGIN", origin.as_uri()), \
                    patch.object(guard.match, "ORIGINS", {origin.as_uri()}):
                real_run = guard.run
                def simulate_cli(args, cwd, env):
                    if args[0] == "git":
                        return real_run(args, cwd, env)
                    self.assertIn("--authorize-music-publish", args)
                    _, private, report = guard.paths()
                    self.assertEqual(args[args.index("--music-private-checkout") + 1],
                                     str(private))
                    self.assertTrue(all((private / path).is_file() for path in guard.PATHS))
                    self.assertFalse((private / "private-unrelated.json").exists())
                    report.mkdir()
                    (report / "rapport.json").write_text(json.dumps({
                        "mode": "publish", "encyclopediaPublicationAuthorized": True,
                        "encyclopediaPreview": False, "musicSnapshotPublicBase": public_base,
                        "musicSnapshotPrivateBase": base}))
                with patch.object(guard, "run", side_effect=simulate_cli):
                    guard.prepare()
                guard.before_push(public_base)
                with self.assertRaises(ValueError):
                    guard.before_push("b" * 40)
                with self.assertRaises(FileExistsError):
                    guard.prepare()
                # Actual independent private commit after local candidate creation.
                (writer / guard.PATHS[0]).write_text('{"revoked":true}\n')
                git(writer, "add", ".")
                git(writer, "commit", "-m", "revocation")
                git(writer, "push", "origin", "main")
                with self.assertRaises(ValueError):
                    guard.before_push(public_base)

    def test_prepare_failure_reports_stage_without_private_data(self):
        for index, name in enumerate(("private_clone", "private_sparse",
                                      "private_checkout", "publisher_cli")):
            with self.subTest(stage=name), tempfile.TemporaryDirectory() as tmp, \
                    patch.dict(os.environ, {**ENV, "RUNNER_TEMP": tmp}), \
                    patch.object(guard.sys, "argv", ["guard", "prepare"]), \
                    patch.object(guard, "run") as run:
                failure = subprocess.CalledProcessError(
                    1, ["private-command"], output=b"private-output",
                    stderr=b"private-error")
                run.side_effect = [None] * index + [failure]
                output = io.StringIO()
                with redirect_stderr(output):
                    self.assertEqual(guard.main(), 1)
                self.assertIn(f"MUSIC_PUBLISHER_DIAG={name}:subprocess_failed",
                              output.getvalue())
                self.assertNotIn("private-command", output.getvalue())
                self.assertNotIn("private-output", output.getvalue())
                self.assertNotIn("private-error", output.getvalue())
                self.assertNotIn("fixture-token", output.getvalue())
                self.assertEqual(run.call_count, index + 1)

    def test_diagnostic_rejects_non_allowlisted_stage(self):
        failure = ValueError("private-error")
        failure.publisher_stage = "private-path"
        self.assertEqual(guard.diagnostic(failure),
                         "MUSIC_PUBLISHER_DIAG=unknown:validation_refused")

    def test_receipt_requires_authorized_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "rapport.json"
            base = "a" * 40
            receipt = {"mode": "publish", "encyclopediaPublicationAuthorized": True,
                       "encyclopediaPreview": False, "musicSnapshotPublicBase": base,
                       "musicSnapshotPrivateBase": "b" * 40}
            report.write_text(json.dumps(receipt))
            self.assertEqual(guard.verify_receipt(report, base), "b" * 40)
            for key, invalid in (("mode", "preview"), ("encyclopediaPublicationAuthorized", 1),
                                 ("encyclopediaPreview", True),
                                 ("musicSnapshotPublicBase", "c" * 40),
                                 ("musicSnapshotPrivateBase", "../bad")):
                with self.subTest(key=key):
                    report.write_text(json.dumps({**receipt, key: invalid}))
                    with self.assertRaises(ValueError):
                        guard.verify_receipt(report, base)

    def test_prepare_python_tests_preserve_the_strict_git_snapshot(self):
        workflow = (guard.ROOT / ".github/workflows/grossesondes-concerts-cloud-sync.yml").read_text()
        prepare = workflow.split("\n  prepare:\n", 1)[1].split("\n  deploy:\n", 1)[0]
        self.assertIn("    env:\n      PYTHONDONTWRITEBYTECODE: '1'", prepare)
        self.assertLess(prepare.index("PYTHONDONTWRITEBYTECODE"),
                        prepare.index("python -m unittest"))
        for prevent in (False, True):
            with self.subTest(prevent_bytecode=prevent), tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                git(repo, "init", "--initial-branch=main")
                git(repo, "config", "user.name", "Test")
                git(repo, "config", "user.email", "test@example.invalid")
                git(repo, "config", "core.excludesFile", os.devnull)
                (repo / "tests").mkdir()
                (repo / "tests/test_fixture.py").write_text(
                    "import unittest\nclass Test(unittest.TestCase):\n"
                    "    def test_fixture(self): self.assertTrue(True)\n")
                git(repo, "add", ".")
                git(repo, "commit", "-m", "fixture")
                self.assertEqual(git(repo, "status", "--porcelain", "--untracked-files=all"), "")
                env = dict(os.environ)
                env.pop("PYTHONPYCACHEPREFIX", None)
                env.pop("PYTHONDONTWRITEBYTECODE", None)
                if prevent:
                    env["PYTHONDONTWRITEBYTECODE"] = "1"
                subprocess.run([sys.executable, "-m", "unittest", "discover",
                                "-s", "tests", "-p", "test_fixture.py"],
                               cwd=repo, env=env, check=True, capture_output=True)
                dirt = git(repo, "status", "--porcelain", "--untracked-files=all")
                if prevent:
                    self.assertEqual(dirt, "")
                    (repo / "unexpected.json").write_text("{}")
                    self.assertIn("unexpected.json", git(repo, "status", "--porcelain",
                                                         "--untracked-files=all"))
                else:
                    self.assertIn("__pycache__", dirt)

    def test_workflow_opt_in_and_guard_before_every_push(self):
        workflow = (guard.ROOT / ".github/workflows/grossesondes-concerts-cloud-sync.yml").read_text()
        self.assertIn("cron: '17 */3 * * *'", workflow)
        self.assertIn('[ "$MODE" = "publish" ] && [ "$GROSSES_ONDES_CONCERTS_MUSIC_PUBLISH" = "enabled" ]', workflow)
        self.assertIn('python scripts/concerts_cloud_sync.py --mode "$MODE"', workflow)
        self.assertIn('echo "music_authorized=false"', workflow)
        self.assertIn("MUSIC_AUTHORIZED: ${{ steps.sync.outputs.music_authorized }}", workflow)
        step = workflow.split("id: commit_catalogue", 1)[1].split("- name: Préparer GitHub Pages", 1)[0]
        self.assertLess(step.index("for attempt"), step.index("before-push"))
        self.assertLess(step.index("before-push"), step.index("git push origin HEAD:main"))
        self.assertIn('before-push --checked-base "$CHECKED_BASE"', step)
        self.assertNotIn("retry_race", step.split("before-push")[1].split("git push")[0])


if __name__ == "__main__":
    unittest.main()
