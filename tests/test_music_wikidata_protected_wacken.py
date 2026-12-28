"""Bounded child -> parent reparse -> private Git checkpoint, no real network."""
from datetime import datetime, timezone
from pathlib import Path
import unittest
from unittest.mock import patch, Mock

from scripts import music_wikidata_protected_wacken as adapter
from scripts import music_wikidata_remote_lease as lease
from scripts import music_wacken_research_storage as storage
from scripts.music_international_admission_client import ServiceHeld
from test_music_wacken_ticket_preview import page
import test_music_wikidata_remote_lease as fixtures

NOW = int(datetime(2026, 12, 8, 14, 49, tzinfo=timezone.utc).timestamp())
DAY = datetime.fromtimestamp(NOW, timezone.utc).date()


def response():
    transport = Mock()
    transport.collect.return_value = page()
    return adapter.collect(DAY, transport=transport)


class ProtectedWackenTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.RemoteLeaseTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.repo = self.fixture.repo
        self.public = self.fixture.root / "public"
        self.public.mkdir()
        self.public_base = "a"*40
        self.remote_head = lease.remote_head

    def execute(self, payload):
        receipt = lease.acquire(self.repo, self.remote_head(self.repo), "name_research",
                                now=NOW, external_hold_until=0)
        self.reserved = self.remote_head(self.repo)
        def head(repo):
            return self.public_base if Path(repo)==self.public else self.remote_head(repo)
        def worker(argv, *, cwd, output, timeout, env):
            self.assertEqual(argv[-2], DAY.isoformat())
            self.assertEqual(cwd, self.public)
            self.assertLessEqual(timeout, 180)
            self.assertNotIn("GITHUB_TOKEN", env)
            self.assertNotIn("GIT_CONFIG_VALUE_0", env)
            Path(argv[-1]).write_bytes(adapter.git_store.encode(payload))
        with patch.object(adapter.remote,"remote_head",side_effect=head), \
             patch.object(adapter.preflight.publisher,"load"), \
             patch.object(adapter.bounded,"run",side_effect=worker) as run:
            result = adapter.execute(receipt,self.public,self.public_base,clock=lambda:NOW+1)
        run.assert_called_once()
        return result

    def test_commit_95_names_not_admissions(self):
        result = self.execute(response())
        self.assertEqual(result, {"wackenCardsObserved":95,"wackenSnapshotsAdded":1,
                                  "serviceHeld":False,"sourceAuthenticated":False,
                                  "admissionsAdded":0,"eventPublicationAllowed":False})
        head = self.remote_head(self.repo)
        state = storage.prior(self.repo, head, today=DAY)[1]
        report = next(iter(state["snapshots"].values()))
        self.assertEqual(len(report["rows"]), 95)
        self.assertIsNone(lease.storage.load(self.repo,head)[0]["reservation"])
        self.assertEqual(set(lease.git_store.git(self.repo,"diff","--name-only",self.reserved,head)
                             .decode().splitlines()), {storage.TARGET,lease.storage.TARGET})

    def test_held_child_commits_only_gate_and_respects_delay(self):
        transport = Mock()
        transport.collect.side_effect = ServiceHeld("wacken", "http_429", 7200)
        result = self.execute(adapter.collect(DAY,transport=transport))
        self.assertTrue(result["serviceHeld"])
        head = self.remote_head(self.repo)
        self.assertIsNone(storage.committed(self.repo,head))
        self.assertEqual(lease.storage.load(self.repo,head)[0]["nextAllowedAt"],NOW+7201)

    def test_parent_refuses_invalid_or_authority_forged_response_without_release(self):
        with self.assertRaises(ValueError):
            self.execute({"document":"not a base64 document","retryAfter":0})
        self.assertEqual(self.remote_head(self.repo),self.reserved)
        self.assertIsNone(storage.committed(self.repo,self.reserved))
        self.assertIsNotNone(lease.storage.load(self.repo,self.reserved)[0]["reservation"])
        with self.assertRaises(ValueError):
            adapter.read_response(dict(response(),admissionsAdded=95),today=DAY)
