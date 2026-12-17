"""Protected discovery adapter: offline fixture command and real Git commit."""
import copy
import datetime as dt
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts import music_wikidata_protected_discovery as discovery
import test_music_wikidata_remote_lease as remote_fixtures
import test_musicbrainz_match_storage as fixtures

NOW = remote_fixtures.NOW


def instant(seconds):
    return dt.datetime.fromtimestamp(seconds, dt.timezone.utc).isoformat()


def prior():
    return {"schema": discovery.audit.DISCOVERY_SCHEMA,
            "publicationAllowed": False, "approvalsProposed": 0,
            "pages": {}, "successfulPages": 0, "nextGenreIndex": 0,
            "lastAttempt": None, "notBefore": None, "lastOutcome": "not_started",
            "research": {"schema": "grossesondes.music.festival-wikidata-research.v1",
                         "publicationAllowed": False, "approvalsProposed": 0,
                         "wikidataCandidates": {"Q1": {"qid": "Q1"}}}}


def result():
    state = prior()
    state.update(lastOutcome="service_held", lastAttempt=instant(NOW),
                 notBefore=instant(NOW+7200.25))
    return state


class ProtectedDiscoveryTests(unittest.TestCase):
    def validate(self, new):
        return discovery.validate_checkpoint(discovery.git_store.encode(prior()),
                     discovery.git_store.encode(new), now=NOW+1, reserved_at=NOW)

    def test_server_hold_rounded_up(self):
        self.assertEqual(self.validate(result()), 7200)

    def test_lost_artist_or_modified_cursor_refused(self):
        bad = result()
        bad["research"]["wikidataCandidates"] = {}
        with self.assertRaises(ValueError):
            self.validate(bad)
        bad = result()
        bad["nextGenreIndex"] = 1
        with self.assertRaises(ValueError):
            self.validate(bad)

    def test_invalid_authority_or_shorter_hold_refused(self):
        bad = result()
        bad["research"]["publicationAllowed"] = True
        with self.assertRaises(ValueError):
            self.validate(bad)
        bad = result()
        bad["notBefore"] = instant(NOW+1)
        with self.assertRaises(ValueError):
            self.validate(bad)

    def test_actual_adapter_uses_private_temp_state_and_atomic_commit(self):
        remote = remote_fixtures.RemoteLeaseTests()
        remote.setUp()
        self.addCleanup(remote.doCleanups)
        private = remote.repo
        (private / discovery.match.SOURCE).write_bytes(discovery.git_store.encode(prior()))
        (private / discovery.match.ENCYCLOPEDIA).write_text("{}", encoding="utf-8")
        remote.git(private, "add", "-A")
        remote.git(private, "commit", "-m", "discovery input")
        remote.git(private, "push", "origin", "main")
        remote.base = discovery.remote.remote_head(private)
        receipt = discovery.remote.acquire(private, remote.base, "discovery",
                                           now=NOW, external_hold_until=0)
        reserved = discovery.remote.remote_head(private)
        public = fixtures.MatchStorageTests()
        public.setUp()
        self.addCleanup(public.doCleanups)
        public.git("remote", "set-url", "origin",
                   "https://github.com/Sarogal/Ondes-Catalogues.git")
        festivals = public.repo / discovery.git_store.FESTIVALS_PATH
        festivals.parent.mkdir(parents=True, exist_ok=True)
        festivals.write_text("{}", encoding="utf-8")
        archive = public.repo / discovery.git_store.FESTIVAL_HISTORY_PATH
        archive.write_bytes(discovery.git_store.encode({"schema":2,"knownFestivals":[]}))
        public.base = public.commit()
        original = discovery.remote.remote_head

        def head(repo):
            return public.base if repo == public.repo else original(repo)

        def fake_process(argv, *, cwd, output, timeout, env):
            self.assertEqual(timeout, 75)
            self.assertEqual(cwd, public.repo)
            self.assertEqual(set(env), {"PATH", "HOME", "LC_ALL", "PYTHONDONTWRITEBYTECODE"})
            archive_arg=Path(argv[argv.index("--archive")+1])
            self.assertEqual(archive_arg.read_bytes(),archive.read_bytes())
            state = Path(argv[argv.index("--state")+1])
            self.assertNotEqual(state, private / discovery.match.SOURCE)
            self.assertEqual(json.loads(state.read_bytes()), prior())
            state.write_bytes(discovery.git_store.encode(result()))

        with patch.object(discovery.remote, "remote_head", side_effect=head), \
                patch.object(discovery.bounded, "run", side_effect=fake_process):
            report = discovery.execute(receipt, public.repo, public.base, clock=lambda: NOW+1)
        self.assertEqual(report, {"status": "service_held", "eventPublicationAllowed": False})
        final = discovery.remote.remote_head(private)
        self.assertEqual(set(remote.git(private, "diff", "--name-only", reserved, final)
                             .decode().splitlines()),
                         {discovery.match.SOURCE, discovery.remote.storage.TARGET})
        state, _ = discovery.remote.storage.load(private, final)
        self.assertIsNone(state["reservation"])
        self.assertEqual(state["nextAllowedAt"], NOW+7201)
