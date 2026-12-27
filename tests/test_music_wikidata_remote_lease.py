"""Exercise remote lease transitions with a real local bare Git remote."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import music_wikidata_remote_lease as lease
import test_musicbrainz_match_storage as fixtures

NOW = 1796278000


class RemoteLeaseTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.MatchStorageTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.remote = self.root / "private.git"
        self.repo = self.fixture.repo
        self.git = lease.git_store.git
        lease.storage.bootstrap(self.repo, self.fixture.base)
        self.fixture.commit()
        self.git(self.repo, "init", "--bare", "--initial-branch=main", str(self.remote))
        self.git(self.repo, "remote", "set-url", "origin", str(self.remote))
        self.git(self.repo, "push", "-u", "origin", "main")
        self.base = lease.remote_head(self.repo)
        allowed = patch.object(lease.match, "ORIGINS", {str(self.remote)})
        allowed.start()
        self.addCleanup(allowed.stop)

    def clone(self):
        other = self.root / "other"
        self.git(self.root, "clone", "--branch", "main", str(self.remote), str(other))
        self.git(other, "config", "user.name", "Fixture")
        self.git(other, "config", "user.email", "fixture@example.invalid")
        return other

    def acquire(self, repo=None, base=None):
        return lease.acquire(repo or self.repo, base or self.base, "batch_qualification",
                             now=NOW, external_hold_until=0)

    def test_committed_lease_and_single_use_callback(self):
        receipt = self.acquire()
        reserved = lease.remote_head(self.repo)
        self.assertNotEqual(reserved, self.base)
        state, _ = lease.storage.load(self.repo, reserved)
        self.assertEqual(state["reservation"]["lane"], "batch_qualification")
        calls = []
        def operation():
            calls.append(lease.remote_head(self.repo))
            return "result", 7200
        self.assertEqual(receipt.execute(operation, clock=lambda: NOW+1), "result")
        finished = lease.remote_head(self.repo)
        state, _ = lease.storage.load(self.repo, finished)
        self.assertIsNone(state["reservation"])
        self.assertEqual(state["nextAllowedAt"], NOW+7201)
        with self.assertRaises(ValueError):
            receipt.execute(operation, clock=lambda: NOW+2)
        self.assertEqual(calls, [reserved])

    def test_stale_competing_checkout_refused(self):
        other = self.clone()
        self.acquire()
        with self.assertRaises(ValueError):
            self.acquire(other)
        self.assertEqual(self.git(other, "status", "--porcelain"), b"")

    def test_competing_push_between_check_and_push_refused(self):
        other = self.clone()
        original_git = self.git
        def race(repo, *args):
            if Path(repo) == self.repo and args[:2] == ("push", "origin"):
                (other / "unrelated.txt").write_text("race", encoding="utf-8")
                original_git(other, "add", "unrelated.txt")
                original_git(other, "commit", "-m", "competing writer")
                original_git(other, "push", "origin", "main")
            return original_git(repo, *args)
        with patch.object(lease.git_store, "git", side_effect=race):
            with self.assertRaises(ValueError):
                self.acquire()
        head = lease.remote_head(other)
        state, _ = lease.storage.load(other, head)
        self.assertIsNone(state["reservation"])

    def test_interruption_requires_expiry_recovery(self):
        receipt = self.acquire()
        reserved = lease.remote_head(self.repo)
        def fail():
            raise RuntimeError("interrupted fixture")
        with self.assertRaises(RuntimeError):
            receipt.execute(fail, clock=lambda: NOW+1)
        with self.assertRaises(ValueError):
            receipt.execute(lambda: self.fail("replay"), clock=lambda: NOW+2)
        with self.assertRaises(ValueError):
            lease.recover(self.repo, reserved, now=NOW+2)
        new_head = lease.recover(self.repo, reserved, now=NOW+lease.gate.TTL)
        state, _ = lease.storage.load(self.repo, new_head)
        self.assertIsNone(state["reservation"])
        self.assertGreater(state["nextAllowedAt"], NOW+lease.gate.TTL)

    def test_external_hold_refuses_without_remote_write(self):
        self.assertIsNone(lease.acquire(self.repo, self.base, "discovery",
                                        now=NOW, external_hold_until=NOW+1))
        self.assertEqual(lease.remote_head(self.repo), self.base)
        self.assertEqual(self.git(self.repo, "status", "--porcelain"), b"")

    def test_expiry_during_readback_never_starts_callback(self):
        receipt = self.acquire()
        clocks = iter((NOW+1, NOW+lease.gate.TTL))
        with self.assertRaises(ValueError):
            receipt.execute(lambda: self.fail("expired callback"), clock=lambda: next(clocks))
        state, _ = lease.storage.load(self.repo, lease.remote_head(self.repo))
        self.assertIsNotNone(state["reservation"])

    def test_discovery_checkpoint_and_release_share_commit(self):
        receipt = lease.acquire(self.repo, self.base, "discovery", now=NOW,
                                external_hold_until=0)
        reserved = lease.remote_head(self.repo)
        prior = lease.match.committed_bytes(self.repo, reserved, lease.match.SOURCE)
        payload = prior + b"\n"
        result = receipt.execute(lambda: (payload, 7200), clock=lambda: NOW+1,
                                 discovery_checkpoint=lambda old, new: new)
        self.assertEqual(result, payload)
        head = lease.remote_head(self.repo)
        self.assertEqual(set(self.git(self.repo, "diff", "--name-only",
                                      reserved, head).decode().splitlines()),
                         {lease.storage.TARGET, lease.match.SOURCE})
        self.assertEqual(lease.match.committed_bytes(self.repo, head, lease.match.SOURCE),
                         payload)
        state, _ = lease.storage.load(self.repo, head)
        self.assertIsNone(state["reservation"])
        self.assertEqual(state["nextAllowedAt"], NOW+7201)

    def test_discovery_validation_failure_keeps_remote_reservation(self):
        receipt = lease.acquire(self.repo, self.base, "discovery", now=NOW,
                                external_hold_until=0)
        reserved = lease.remote_head(self.repo)
        def refuse(old, result):
            raise ValueError("invalid checkpoint")
        with self.assertRaises(ValueError):
            receipt.execute(lambda: ("bad", 0), clock=lambda: NOW+1,
                            discovery_checkpoint=refuse)
        self.assertEqual(lease.remote_head(self.repo), reserved)
        self.assertIsNotNone(lease.storage.load(self.repo, reserved)[0]["reservation"])

    def test_wrong_lane_refuses_discovery_checkpoint_before_operation(self):
        receipt = self.acquire()
        with self.assertRaises(ValueError):
            receipt.execute(lambda: self.fail("unexpected callback"),
                            clock=lambda: NOW+1,
                            discovery_checkpoint=lambda old, new: new)


    def initialize_single(self):
        target = self.repo / lease.memories.SINGLE_TARGET
        target.write_bytes(lease.git_store.encode(lease.memories.single.empty()))
        self.git(self.repo, "add", "--", lease.memories.SINGLE_TARGET)
        self.git(self.repo, "commit", "-m", "Initialize single-source memory")
        self.git(self.repo, "push", "origin", "main")
        self.base = lease.remote_head(self.repo)

    def single_proposal(self):
        import copy
        import datetime as dt
        from test_music_international_admission_contract import WD, Q
        entity = copy.deepcopy(WD)
        del entity["claims"]["P434"]
        state = lease.memories.single.admit_wikidata(lease.memories.single.empty(),
                    entity, expected_qid=Q, expected_name="Example Band",
                    today=dt.date(2026, 12, 4), genre_attested=lambda _: True)
        return lease.git_store.encode(state)

    def test_single_admission_and_release_in_same_remote_commit(self):
        self.initialize_single()
        receipt = lease.acquire(self.repo, self.base, "name_research", now=NOW,
                                external_hold_until=0)
        reserved = lease.remote_head(self.repo)
        payload = self.single_proposal()
        receipt.execute(lambda: (payload, 3600), clock=lambda: NOW+1,
                        single_checkpoint=lambda old, new: new)
        head = lease.remote_head(self.repo)
        self.assertEqual(set(self.git(self.repo, "diff", "--name-only",
                                      reserved, head).decode().splitlines()),
                         {lease.storage.TARGET, lease.memories.SINGLE_TARGET})
        self.assertEqual(lease.memories.single_load(self.repo, head)[1], payload)
        self.assertIsNone(lease.storage.load(self.repo, head)[0]["reservation"])

    def test_single_checkpoint_refuses_revoke_and_preserves_lease(self):
        self.initialize_single()
        receipt = lease.acquire(self.repo, self.base, "name_research", now=NOW,
                                external_hold_until=0)
        reserved = lease.remote_head(self.repo)
        invalid = lease.memories.single.empty()
        invalid["revoked"] = ["wikidata:Q1"]
        payload = lease.git_store.encode(invalid)
        with self.assertRaises(ValueError):
            receipt.execute(lambda: (payload, 0), clock=lambda: NOW+1,
                            single_checkpoint=lambda old, new: new)
        self.assertEqual(lease.remote_head(self.repo), reserved)
        self.assertIsNotNone(lease.storage.load(self.repo, reserved)[0]["reservation"])

    def test_single_checkpoint_wrong_lane_refused(self):
        self.initialize_single()
        receipt = lease.acquire(self.repo, self.base, "discovery", now=NOW,
                                external_hold_until=0)
        with self.assertRaises(ValueError):
            receipt.execute(lambda: self.fail("unexpected callback"), clock=lambda: NOW+1,
                            single_checkpoint=lambda old, new: new)


    def test_single_checkpoint_cannot_mix_with_name_checkpoint(self):
        self.initialize_single()
        receipt = lease.acquire(self.repo, self.base, "name_research", now=NOW,
                                external_hold_until=0)
        with self.assertRaises(ValueError):
            receipt.execute(lambda: self.fail("unexpected callback"), clock=lambda: NOW+1,
                            name_checkpoint=lambda old, new: new,
                            single_checkpoint=lambda old, new: new)


    def test_targeted_checkpoint_selects_only_one_private_path(self):
        self.initialize_single()
        receipt = lease.acquire(self.repo, self.base, "name_research", now=NOW,
                                external_hold_until=0)
        reserved = lease.remote_head(self.repo)
        payload = self.single_proposal()
        receipt.execute(lambda: (payload, 3600), clock=lambda: NOW+1,
                        targeted_checkpoint=lambda result: ("single", lambda old, new: new))
        head = lease.remote_head(self.repo)
        self.assertEqual(set(self.git(self.repo, "diff", "--name-only",
                                      reserved, head).decode().splitlines()),
                         {lease.storage.TARGET, lease.memories.SINGLE_TARGET})

    def test_targeted_checkpoint_can_release_without_artist_write(self):
        receipt = lease.acquire(self.repo, self.base, "name_research", now=NOW,
                                external_hold_until=0)
        reserved = lease.remote_head(self.repo)
        receipt.execute(lambda: ("held", 7200), clock=lambda: NOW+1,
                        targeted_checkpoint=lambda result: (None, None))
        head = lease.remote_head(self.repo)
        self.assertEqual(self.git(self.repo, "diff", "--name-only", reserved, head)
                         .decode().splitlines(), [lease.storage.TARGET])
        self.assertEqual(lease.storage.load(self.repo, head)[0]["nextAllowedAt"], NOW+7201)



class BookingLeaseTests(unittest.TestCase):
    def setUp(self):
        self.fixture = RemoteLeaseTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.repo = self.fixture.repo
        self.git = lease.git_store.git
        self.target = lease.match.BOOKING_ROSTER_TARGET

    def acquire(self, at=NOW, lane="name_research"):
        return lease.acquire(self.repo, lease.remote_head(self.repo), lane,
                             now=at, external_hold_until=0)

    def report(self, at=NOW, name="Example"):
        from datetime import datetime, timezone
        from test_music_booking_roster_html import page, card, Index
        from scripts import music_booking_roster_html as reader
        from scripts import music_booking_roster_discovery as discovery
        day = datetime.fromtimestamp(at, timezone.utc).date()
        return reader.preview_html(page(card(name=name)), source_url=discovery.ROSTER_URL,
                                   observed_on=day, today=day, name_index=Index())

    def test_create_and_refresh_atomically_with_shared_lease_release(self):
        receipt = self.acquire()
        reserved = lease.remote_head(self.repo)
        report = self.report()
        receipt.execute(lambda: (report, 0), clock=lambda: NOW+1, booking_report=True)
        head = lease.remote_head(self.repo)
        self.assertEqual(set(self.git(self.repo, "diff", "--name-status", reserved, head)
                             .decode().splitlines()),
                         {"M\t" + lease.storage.TARGET, "A\t" + self.target})
        first = lease.match.committed_bytes(self.repo, head, self.target)
        state = lease.storage.load(self.repo, head)[0]
        self.assertIsNone(state["reservation"])
        self.assertEqual(state["nextAllowedAt"], NOW+1+lease.gate.COOLDOWN)
        at = NOW+86400
        receipt = self.acquire(at)
        reserved = lease.remote_head(self.repo)
        receipt.execute(lambda: (self.report(at, "Other"), 0), clock=lambda: at+1,
                        booking_report=True)
        head = lease.remote_head(self.repo)
        self.assertEqual(set(self.git(self.repo, "diff", "--name-status", reserved, head)
                             .decode().splitlines()),
                         {"M\t" + lease.storage.TARGET, "M\t" + self.target})
        before = lease.git_store.decode(first)["snapshots"]
        after = lease.git_store.decode(lease.match.committed_bytes(self.repo,head,self.target))["snapshots"]
        self.assertEqual(len(after), 2)
        self.assertTrue(all(after[k] == v for k,v in before.items()))

    def test_hold_preserves_retry_after_without_creating_memory(self):
        receipt = self.acquire()
        reserved = lease.remote_head(self.repo)
        receipt.execute(lambda: (None, 7200), clock=lambda: NOW+1, booking_report=True)
        head = lease.remote_head(self.repo)
        self.assertEqual(self.git(self.repo, "diff", "--name-only", reserved, head)
                         .decode().splitlines(), [lease.storage.TARGET])
        self.assertIsNone(lease.match.committed_bytes(self.repo, head, self.target))
        self.assertEqual(lease.storage.load(self.repo, head)[0]["nextAllowedAt"], NOW+7201)

    def test_tampered_observation_cannot_release_lease(self):
        receipt = self.acquire()
        head = lease.remote_head(self.repo)
        report = self.report()
        report["publicationAllowed"] = True
        with self.assertRaises(ValueError):
            receipt.execute(lambda: (report, 0), clock=lambda: NOW+1, booking_report=True)
        self.assertEqual(lease.remote_head(self.repo), head)
        self.assertIsNotNone(lease.storage.load(self.repo, head)[0]["reservation"])
        self.assertFalse((self.repo / self.target).exists())

    def test_wrong_lane_refused_before_network(self):
        receipt = self.acquire(lane="discovery")
        with self.assertRaises(ValueError):
            receipt.execute(lambda: self.fail("unexpected network"), clock=lambda: NOW+1,
                            booking_report=True)
    def test_mixed_checkpoint_refused_before_network(self):
        receipt = self.acquire()
        with self.assertRaises(ValueError):
            receipt.execute(lambda: self.fail("unexpected network"), clock=lambda: NOW+1,
                            name_checkpoint=lambda old, new: new, booking_report=True)

    def test_exact_replay_releases_without_duplicate_snapshot(self):
        receipt = self.acquire()
        report = self.report()
        receipt.execute(lambda: (report, 0), clock=lambda: NOW+1, booking_report=True)
        head = lease.remote_head(self.repo)
        first = lease.match.committed_bytes(self.repo, head, self.target)
        at = NOW+lease.gate.COOLDOWN+1
        receipt = self.acquire(at)
        reserved = lease.remote_head(self.repo)
        receipt.execute(lambda: (report, 0), clock=lambda: at+1, booking_report=True)
        head = lease.remote_head(self.repo)
        self.assertEqual(self.git(self.repo, "diff", "--name-only", reserved, head)
                         .decode().splitlines(), [lease.storage.TARGET])
        self.assertEqual(lease.match.committed_bytes(self.repo, head, self.target), first)

    def test_deleted_memory_never_recreated(self):
        receipt = self.acquire()
        receipt.execute(lambda: (self.report(), 0), clock=lambda: NOW+1, booking_report=True)
        self.git(self.repo, "rm", "--", self.target)
        self.git(self.repo, "commit", "-m", "Deleted fixture")
        self.git(self.repo, "push", "origin", "main")
        at = NOW+86400
        receipt = self.acquire(at)
        with self.assertRaises(ValueError):
            receipt.execute(lambda: self.fail("unexpected network"), clock=lambda: at+1,
                            booking_report=True)
        self.assertFalse((self.repo / self.target).exists())
