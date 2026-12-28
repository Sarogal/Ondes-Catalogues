"""Private name research validation and atomic transaction integration."""
import copy
from contextlib import nullcontext
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts import music_wikidata_protected_names as names
import test_music_wikidata_remote_lease as remote_fixtures
import test_musicbrainz_match_storage as fixtures

NOW = remote_fixtures.NOW


def prior():
    return {"schema": names.audit.NAME_SCHEMA, "publicationAllowed": False,
            "approvalsProposed": 0, "asOf": "2026-12-03", "namesChecked": 0,
            "entries": {"fixture": {"identityVerified": False, "publicationAllowed": False}},
            "serviceFailureKind": None, "serviceRetryAfterKey": None,
            "serviceNotBefore": 0, "serviceHoldObservedAt": 0}


def result():
    state = prior()
    state.update(namesChecked=1, serviceFailureKind="maxlag",
                 serviceRetryAfterKey="fixture", serviceNotBefore=NOW+7200,
                 serviceHoldObservedAt=NOW)
    return state


class ProtectedNamesTests(unittest.TestCase):
    def validate(self, new, old=None):
        return names.validate_checkpoint(names.git_store.encode(prior() if old is None else old),
                     names.git_store.encode(new), now=NOW+1, reserved_at=NOW)

    def test_service_hold_preserved(self):
        self.assertEqual(self.validate(result()), 7199)

    def test_entry_removal_or_unearned_authority_refused(self):
        bad = result()
        bad["entries"] = {}
        with self.assertRaises(ValueError):
            self.validate(bad)
        bad = result()
        bad["entries"]["fixture"]["identityVerified"] = True
        with self.assertRaises(ValueError):
            self.validate(bad)

    def test_directory_review_hints_remain_private_and_unverified(self):
        new = result()
        entry = new["entries"]["fixture"]
        entry.update(status="hypothesis",qid="Q123",
                     directoryReviewHints={"artistTypeHint":"Group",
                         "musicbrainzIdHints":[],"genreQidHints":["Q38848"],
                         "identityAuthenticated":False,"genreAuthenticated":False,
                         "eventPublicationAllowed":False})
        self.assertEqual(self.validate(new),7199)
        entry["directoryReviewHints"]["genreAuthenticated"] = True
        with self.assertRaises(ValueError):
            self.validate(new)

    def test_no_check_cannot_clear_hold_or_change_memory(self):
        old = result()
        bad = prior()
        with self.assertRaises(ValueError):
            self.validate(bad, old)
        bad = prior()
        bad["entries"]["new"] = {"identityVerified": False, "publicationAllowed": False}
        with self.assertRaises(ValueError):
            self.validate(bad)

    def test_active_hold_and_over_budget_refused(self):
        with self.assertRaises(ValueError):
            self.validate(result(), result())
        bad = result()
        bad["namesChecked"] = 25
        with self.assertRaises(ValueError):
            self.validate(bad)

    def _actual_adapter(self, booking_labels=None, wacken_labels=None, summer_labels=None):
        fixture = remote_fixtures.RemoteLeaseTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        private = fixture.repo
        (private / names.match.NAME_RESEARCH).write_bytes(names.git_store.encode(prior()))
        (private / names.match.INTAKE_REGISTRY).write_bytes(
            names.git_store.encode({"schema": "grossesondes.concert.intake.v1"}))
        fixture.git(private, "add", "-A")
        fixture.git(private, "commit", "-m", "name input")
        fixture.git(private, "push", "origin", "main")
        fixture.base = names.remote.remote_head(private)
        receipt = names.remote.acquire(private, fixture.base, "name_research",
                                       now=NOW, external_hold_until=0)
        reserved = names.remote.remote_head(private)
        public = fixtures.MatchStorageTests()
        public.setUp()
        self.addCleanup(public.doCleanups)
        public.git("remote", "set-url", "origin",
                   "https://github.com/Sarogal/Ondes-Catalogues.git")
        festivals = public.repo / names.git_store.FESTIVALS_PATH
        festivals.parent.mkdir(parents=True, exist_ok=True)
        festivals.write_bytes(names.git_store.encode({"schema":1,"festivals":[]}))
        archive = public.repo / names.git_store.FESTIVAL_HISTORY_PATH
        archive.write_bytes(names.git_store.encode({"schema":2,"knownFestivals":[]}))
        public.base = public.commit()
        original = names.remote.remote_head
        def head(repo):
            return public.base if repo == public.repo else original(repo)
        def fake_process(argv, *, cwd, output, timeout, env):
            self.assertEqual(timeout, 180)
            self.assertEqual(set(env), {"PATH", "HOME", "LC_ALL", "PYTHONDONTWRITEBYTECODE"})
            festival_path = Path(argv[argv.index("--festivals")+1])
            self.assertEqual(festival_path.read_bytes(), festivals.read_bytes())
            archive_path = Path(argv[argv.index("--archive")+1])
            self.assertEqual(archive_path.read_bytes(), archive.read_bytes())
            if booking_labels is None:
                self.assertNotIn("--booking-names",argv)
            else:
                booking_path = Path(argv[argv.index("--booking-names")+1])
                self.assertEqual(names.git_store.decode(booking_path.read_bytes()),booking_labels)
            if wacken_labels is None:
                self.assertNotIn("--wacken-names",argv)
            else:
                wacken_path = Path(argv[argv.index("--wacken-names")+1])
                self.assertEqual(names.git_store.decode(wacken_path.read_bytes()),wacken_labels)
            if summer_labels is None:
                self.assertNotIn("--summer-breeze-names",argv)
            else:
                summer_path = Path(argv[argv.index("--summer-breeze-names")+1])
                self.assertEqual(names.git_store.decode(summer_path.read_bytes()),summer_labels)
            path = Path(argv[argv.index("--out")+1])
            self.assertNotEqual(path, private / names.match.NAME_RESEARCH)
            self.assertEqual(path.read_bytes(), names.git_store.encode(prior()))
            path.write_bytes(names.git_store.encode(result()))
        selection = (nullcontext() if booking_labels is None else
                     patch.object(names.booking,"committed_names",return_value=booking_labels))
        wacken_selection = (nullcontext() if wacken_labels is None else
                            patch.object(names.wacken,"committed_names",return_value=wacken_labels))
        summer_selection = (nullcontext() if summer_labels is None else
                            patch.object(names.summer_breeze,"committed_names",return_value=summer_labels))
        with selection, wacken_selection, summer_selection, patch.object(names.remote, "remote_head", side_effect=head), \
                patch.object(names.bounded, "run", side_effect=fake_process):
            report = names.execute(receipt, public.repo, public.base, clock=lambda: NOW+1)
        self.assertEqual(report, {"namesChecked": 1, "serviceHeld": True,
                                  "eventPublicationAllowed": False})
        final = names.remote.remote_head(private)
        self.assertEqual(set(fixture.git(private, "diff", "--name-only", reserved, final)
                             .decode().splitlines()),
                         {names.match.NAME_RESEARCH, names.remote.storage.TARGET})
        state, _ = names.remote.storage.load(private, final)
        self.assertIsNone(state["reservation"])
        self.assertEqual(state["nextAllowedAt"], NOW+7200)

    def test_actual_adapter_commits_checkpoint_with_release(self):
        self._actual_adapter()

    def test_actual_adapter_passes_only_selected_public_names(self):
        self._actual_adapter(["Booking Example"])

    def test_wrong_lane_refuses_named_checkpoint_before_callback(self):
        fixture = remote_fixtures.RemoteLeaseTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        receipt = fixture.acquire()
        with self.assertRaises(ValueError):
            receipt.execute(lambda: self.fail("unexpected callback"),
                            clock=lambda: NOW+1, name_checkpoint=lambda old, new: new)

    def test_actual_adapter_passes_both_rosters(self):
        self._actual_adapter(["Booking Example"], ["Wacken Example"])

    def test_actual_adapter_passes_three_rosters(self):
        self._actual_adapter(["Booking Example"], ["Wacken Example"], ["Summer Example"])
