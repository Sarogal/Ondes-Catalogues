"""Private roster observation persistence with real temporary Git checkouts."""
import copy
from datetime import timedelta
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts import music_booking_roster_html as reader
from scripts import music_booking_roster_discovery as discovery
from scripts import music_booking_roster_memory as memory
from scripts import music_booking_roster_storage as storage
from test_music_booking_roster_html import DAY, Index, card, page


class AcceptedIndex:
    def lookup(self, name):
        return {"status": "accepted_identity_candidate", "identityKey": "fixture",
                "requiresIndependentEventIdentity": True, "eventPublicationAllowed": False}


def report(html=None, index=None, day=DAY):
    return reader.preview_html(html or page(card()), source_url=discovery.ROSTER_URL,
                               observed_on=day, today=day, name_index=index or Index())


class MemoryTests(unittest.TestCase):
    def test_replay_does_not_freeze_identity_status_and_preserves_history(self):
        first = memory.observe(memory.empty(), report(), today=DAY)
        same = memory.observe(first, report(index=AcceptedIndex()), today=DAY)
        self.assertEqual(first, same)
        snapshot = next(iter(first["snapshots"].values()))
        self.assertNotIn("identityHint", snapshot["profileHints"][0])
        plan = memory.current_plan(snapshot, today=DAY, name_index=AcceptedIndex())
        self.assertEqual(plan["counts"]["existing_admission_candidate"], 1)
        self.assertFalse(plan["eventPublicationAllowed"])
        self.assertEqual(plan["admissionsAdded"], 0)
        next_day = DAY + timedelta(days=1)
        updated = memory.observe(first, report(page(card(genre="Death metal")), day=next_day),
                                 today=next_day)
        self.assertEqual(len(updated["snapshots"]), 2)
        self.assertTrue(all(updated["snapshots"][k] == v for k,v in first["snapshots"].items()))

    def test_tampering_and_future_observations_rejected(self):
        for change in (
                lambda r: r.update(publicationAllowed=True),
                lambda r: r["plan"].update(admissionsAdded=1),
                lambda r: r["profileHints"][0].update(logoCandidateUrl="https://evil.example/x"),
                lambda r: r["profileHints"][0].update(verified=True),
                lambda r: r["plan"].update(distinctProfileUrls=True),
                lambda r: r["plan"].update(observedOn="2027-01-01")):
            r = report()
            change(r)
            with self.assertRaises(ValueError):
                memory.observe(memory.empty(), r, today=DAY)
        first = memory.observe(memory.empty(), report(), today=DAY)
        conflicting = report()
        conflicting["profileHints"][0]["genreHintText"] = "Death metal"
        with self.assertRaises(ValueError):
            memory.observe(first, conflicting, today=DAY)

    def test_capacity_refuses_without_evicting(self):
        state = memory.empty()
        for i in range(memory.MAX_SNAPSHOTS):
            day = DAY - timedelta(days=i)
            state = memory.observe(state, report(day=day), today=DAY)
        original = copy.deepcopy(state)
        self.assertEqual(memory.observe(state, report(), today=DAY), original)
        with self.assertRaises(ValueError):
            memory.observe(state, report(day=DAY-timedelta(days=memory.MAX_SNAPSHOTS)), today=DAY)
        self.assertEqual(state, original)


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name).resolve()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("remote", "add", "origin", "https://github.com/Sarogal/GrossesOndes")
        self.target = self.repo / storage.TARGET
        self.target.parent.mkdir(parents=True)
        (self.target.parent / ".keep").write_text("")
        self.pin()

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args],
                                       stderr=subprocess.PIPE).decode().strip()

    def pin(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "Fixture")
        self.base = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/main", self.base)

    def run_store(self, mode="preview", observation=None):
        return storage.run(self.repo, self.base, report=observation or report(),
                           today=DAY, mode=mode)

    def test_preview_bootstrap_replay_then_refresh(self):
        self.assertFalse(self.run_store()["localWritePerformed"])
        self.assertFalse(self.target.exists())
        with self.assertRaises(ValueError):
            self.run_store("refresh")
        out = self.run_store("bootstrap")
        self.assertTrue(out["localWritePerformed"])
        self.assertFalse(out["committed"])
        self.assertEqual(out["admissionsAdded"], 0)
        self.assertEqual(self.git("status", "--porcelain"), "?? " + storage.TARGET)
        self.pin()
        original = self.target.read_bytes()
        self.assertFalse(self.run_store("refresh", report(index=AcceptedIndex()))["localWritePerformed"])
        self.assertEqual(original, self.target.read_bytes())
        out = self.run_store("refresh", report(page(card(name="New", slug="new"))))
        self.assertEqual(out["snapshotsAfter"], 2)
        old, new = json.loads(original), json.loads(self.target.read_bytes())
        self.assertTrue(all(new["snapshots"][k] == v for k,v in old["snapshots"].items()))
        self.assertEqual(self.git("status", "--porcelain"), "M " + storage.TARGET)

    def test_deleted_memory_never_bootstraps_again(self):
        self.run_store("bootstrap")
        self.pin()
        self.target.unlink()
        self.pin()
        for mode in ("preview", "bootstrap", "refresh"):
            with self.assertRaises(ValueError):
                self.run_store(mode)
        self.assertFalse(self.target.exists())

    def test_wrong_origin_dirty_and_invalid_report_refused(self):
        broken = report()
        broken["publicationAllowed"] = True
        with self.assertRaises(ValueError):
            self.run_store("bootstrap", broken)
        (self.repo / "dirty").write_text("dirty")
        with self.assertRaises(ValueError):
            self.run_store("bootstrap")
        (self.repo / "dirty").unlink()
        self.git("remote", "set-url", "origin", "https://github.com/Sarogal/Ondes-Catalogues")
        with self.assertRaises(ValueError):
            self.run_store("bootstrap")
        self.assertFalse(self.target.exists())
