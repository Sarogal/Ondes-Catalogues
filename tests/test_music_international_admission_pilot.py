"""Trusted Git pilot: no external calls until the committed reservation."""
import copy
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts import music_international_publisher_pilot as pilot
from scripts import music_international_admission_client as client
from scripts import music_publisher_registry_git as storage
from test_music_international_admission_contract import WD, MB, Q, M

NOW = 1796198400


class Transport:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = 0

    def fetch_pair(self, qid, mbid):
        self.calls += 1
        if self.fail:
            raise client.ServiceHeld("musicbrainz", "http_429", 7200)
        return copy.deepcopy((WD, MB))


class InternationalPilotTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.git("init", "-b", "main")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Pilot fixture")
        (self.root / "README").write_text("fixture")
        self.base = self.commit()

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args],
                                       stderr=subprocess.DEVNULL).decode().strip()

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-m", "fixture")
        sha = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/main", sha)
        return sha

    def test_committed_reservation_required_and_admission_is_durable(self):
        result = pilot.reserve(self.root, self.base, Q, M, now=NOW)
        self.assertTrue(result["reserved"])
        transport = Transport()
        with self.assertRaises(ValueError):
            pilot.finish(self.root, self.base, Q, M, reserved_at=NOW,
                         now=NOW, transport=transport)
        self.assertEqual(transport.calls, 0)
        reserved = self.commit()
        result = pilot.finish(self.root, reserved, Q, M, reserved_at=NOW,
                              now=NOW+1, transport=transport)
        self.assertEqual(result["status"], "accepted")
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertEqual(transport.calls, 1)
        committed = self.commit()
        self.assertEqual(pilot.reserve(self.root, committed, Q, M,
                                      now=NOW+86400)["status"], "not_due_or_already_known")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_service_hold_is_persisted_and_stale_reservation_not_replayed(self):
        pilot.reserve(self.root, self.base, Q, M, now=NOW)
        reserved = self.commit()
        transport = Transport(True)
        with self.assertRaises(ValueError):
            pilot.finish(self.root, reserved, Q, M, reserved_at=NOW,
                         now=NOW+3600, transport=transport)
        self.assertEqual(transport.calls, 0)
        result = pilot.finish(self.root, reserved, Q, M, reserved_at=NOW,
                              now=NOW+1, transport=transport)
        self.assertEqual(result["status"], "held")
        self.assertEqual(result["heldSource"], "musicbrainz")
        self.assertEqual(result["heldReason"], "http_429")
        self.assertEqual(result["nextAllowedAt"], NOW+7201)
        sha = self.commit()
        self.assertFalse(pilot.reserve(self.root, sha, Q, M, now=NOW+7200)["reserved"])

    def test_scheduled_directory_requires_qualified_pilot_and_respects_hold(self):
        def forbidden(token):
            self.fail("Private directory must not be read before the gate")
        result = pilot.reserve_directory(self.root, self.base, now=NOW,
                                         scheduled=True, read_index=forbidden)
        self.assertEqual(result["status"], "pilot_not_qualified")
        self.assertEqual(self.git("status", "--porcelain"), "")
        pilot.reserve(self.root, self.base, Q, M, now=NOW)
        sha = self.commit()
        result = pilot.reserve_directory(self.root, sha, now=NOW+1,
                                         read_index=forbidden)
        self.assertEqual(result["status"], "previous_reservation_held")
        pilot.finish(self.root, sha, Q, M, reserved_at=NOW, now=NOW+2,
                     transport=Transport())
        sha = self.commit()
        result = pilot.reserve_directory(self.root, sha, now=NOW+3,
                                         scheduled=True, read_index=forbidden)
        self.assertFalse(result["reserved"])

    def test_crash_recovery_and_deleted_state_refuse_automatic_rebootstrap(self):
        pilot.reserve(self.root, self.base, Q, M, now=NOW)
        sha = self.commit()
        self.assertEqual(pilot.reserve(self.root, sha, Q, M, now=NOW+10)["status"],
                         "previous_reservation_held")
        self.assertEqual(pilot.reserve(self.root, sha, Q, M, now=NOW+3600)["status"],
                         "recovered")
        self.commit()
        (self.root / pilot.STATE_PATH).unlink()
        sha = self.commit()
        with self.assertRaises(ValueError):
            pilot.reserve(self.root, sha, Q, M, now=NOW+86400)

    def test_matches_reserve_only_and_keep_service_hold(self):
        from scripts import musicbrainz_match_history as history
        from scripts import music_international_admission_scheduler as scheduler
        from test_musicbrainz_match_history import report, INPUT
        from test_musicbrainz_wikidata_research_batch import row, state
        today = scheduler.day_for(NOW)
        memory = history.incorporate(history.empty(), report((Q, M)),
                                     today=today, input_sha=INPUT)
        checkpoint = state(row(Q, [M]))
        calls = []
        def read(token):
            calls.append(True)
            return memory, checkpoint
        result = pilot.reserve_matches(self.root, self.base, now=NOW, read_snapshot=read)
        self.assertTrue(result["reserved"])
        self.assertEqual(len(calls), 1)
        sha = self.commit()
        self.assertFalse(pilot.reserve_matches(self.root, sha, now=NOW+1,
                                              read_snapshot=read)["reserved"])
        self.assertEqual(len(calls), 1)
        transport = Transport()
        result = pilot.finish(self.root, sha, Q, M, reserved_at=NOW,
                              now=NOW+2, transport=transport)
        self.assertEqual(result["status"], "accepted")
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertEqual(transport.calls, 1)


if __name__ == "__main__":
    unittest.main()
