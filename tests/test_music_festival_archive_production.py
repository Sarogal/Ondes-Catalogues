"""End-to-end private Git checkpoints with disposable local remotes, no network."""
import datetime as dt
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import music_festival_archive_engine as engine
from scripts import music_festival_archive_production as prod
from scripts import music_publisher_registry_git as store


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args],
                                   stderr=subprocess.DEVNULL).decode().strip()


class TestPrivateArchiveProduction(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.public, self.private, self.remote = root/"public", root/"private", root/"remote.git"
        for p in (self.public, self.private, self.remote):
            p.mkdir()
        git(self.remote, "init", "--bare", "--initial-branch=main")
        for p in (self.public, self.private):
            git(p, "init", "--initial-branch=main")
            git(p, "config", "user.name", "fixture")
            git(p, "config", "user.email", "fixture@example.invalid")
        for path, data in ((engine.REGISTRY, {"schema":engine.CONFIG_SCHEMA,"festivals":[
                {"slug":"graspop-metal-meeting","name":"Graspop","country":"Belgium","adapter":"graspop-history"},
                {"slug":"summer-breeze","name":"Summer Breeze","country":"Germany","adapter":"summer-breeze-history"}]}),
                (engine.HISTORY, {"schema":2,"knownFestivals":[]})):
            dest = self.public/path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(json.dumps(data))
        git(self.public, "add", ".")
        git(self.public, "commit", "-m", "config")
        self.pub_base = git(self.public, "rev-parse", "HEAD")
        d = (self.private/prod.TARGET).parent
        d.mkdir(parents=True)
        (d/"existing.json").write_text('{"protected":true}')
        git(self.private, "add", ".")
        git(self.private, "commit", "-m", "initial private")
        git(self.private, "remote", "add", "origin", str(self.remote))
        git(self.private, "push", "-u", "origin", "main")
        self.day = dt.date(2026,12,30)
        for obj, attr, fn in (
            (prod, "check_public", lambda repo, base: self.assertEqual(git(repo,"rev-parse","HEAD"),base)),
            (prod.match, "check_checkout", self.check_checkout),
        ):
            p = patch.object(obj, attr, side_effect=fn); p.start(); self.addCleanup(p.stop)
        p = patch("scripts.music_targeted_admission_plan.committed_archive", return_value=None)
        p.start(); self.addCleanup(p.stop)

    def check_checkout(self, repo, base):
        # Only the production HTTPS origin check is replaced; real Git
        # checkout, origin tracking ref and worktree integrity are checked.
        store.pinned_main(repo, base)
        self.assertEqual(git(repo,"status","--porcelain","--untracked-files=all"),"")

    def run_cycle(self, transport):
        return prod.run(self.public,self.pub_base,self.private,git(self.private,"rev-parse","HEAD"),
                        clock=lambda: self.day,transport=transport)

    def test_reserved_before_network_and_no_replay(self):
        calls=[]
        def fetch(public,url):
            reserved=json.loads(git(self.remote,"show","main:"+prod.TARGET))
            self.assertEqual(reserved["pages"][url]["status"],"held")
            self.assertEqual(reserved["pages"][url]["lastAttempt"],self.day.isoformat())
            self.assertEqual(git(self.private,"rev-parse","HEAD"),git(self.remote,"rev-parse","main"))
            calls.append(url)
            return '<a href="/en/history/2024">2024</a>'
        first=self.run_cycle(fetch)
        self.assertEqual((first["requestsAttempted"],first["committedCheckpoints"],first["reviewedSources"]),(1,2,1))
        self.assertEqual(self.run_cycle(fetch)["requestsAttempted"],0)
        self.assertEqual(len(calls),1)
        self.day += dt.timedelta(days=1)
        def roster(public,url):
            return '<h2>Played AT GMM in 2024</h2><ul><li>Example</li></ul>'
        result=self.run_cycle(roster)
        self.assertEqual(result["observedLabels"],1)
        self.assertEqual(result["reviewCounts"],{"new_archive_candidate":1})
        self.assertEqual(result["admissionsAdded"],0)
        self.assertEqual(git(self.remote,"show","main:automation/concerts/intake/existing.json"),'{"protected":true}')

    def test_missing_edition_prioritized_without_extra_request_or_admission(self):
        import hashlib
        from automation.concerts import music_specialized_archive_admissions as specialized
        # This fixture is a fully pinned *partial* editorial archive. A bare
        # row from another year is research-only and cannot influence priority.
        reviewed = {"slug":"graspop-metal-meeting","startDate":"1996-06-30",
                    "endDate":"1996-06-30","source":"https://www.graspop.be/en/history/1996",
                    "corroboratingSource":"https://example.invalid/1996","coverage":"partial",
                    "performanceVerified":False,"lineup":["Known Band"]}
        digest = hashlib.sha256(json.dumps(reviewed, sort_keys=True, ensure_ascii=False,
            separators=(",", ":")).encode("utf-8")).hexdigest()
        candidate = dict(reviewed, startDate="1997-06-29", endDate="1997-06-29",
                         source="https://www.graspop.be/en/history/1997", lineup=["Other Band"])
        archive = {"schema":2,"knownFestivals":[reviewed, candidate]}
        calls = []
        root = engine.ADAPTERS["graspop-history"][0]

        def fetch(public, url):
            calls.append(url)
            if url == root:
                return '<a href="/en/history/1996">1996</a><a href="/en/history/1997">1997</a>'
            return '<h2>Played AT GMM in '+url[-4:]+'</h2><ul><li>New Band</li></ul>'

        with patch.dict(specialized.REVIEWED_EDITIONS, {specialized._key(reviewed):digest}), \
                patch("scripts.music_targeted_admission_plan.committed_archive", return_value=archive):
            self.assertEqual(engine.reviewed_edition_years(archive, self.day),
                             {("graspop-metal-meeting", 1996)})
            self.run_cycle(fetch)
            self.day += dt.timedelta(days=1)
            second = self.run_cycle(fetch)
            self.assertEqual(calls, [root, root+"/1997"])
            self.assertEqual(second["requestsAttempted"],1)
            self.assertEqual(second["admissionsAdded"],0)
            self.assertEqual(self.run_cycle(fetch)["requestsAttempted"],0)
            self.day += dt.timedelta(days=1)
            third = self.run_cycle(fetch)
            self.assertEqual(calls[-1],root+"/1996")
            self.assertEqual(third["rosterPages"],2)
            self.assertFalse(third["publicationAllowed"])

    def test_daily_budget_shared_across_origins_and_restarts(self):
        calls = []
        graspop = engine.ADAPTERS["graspop-history"][0]
        summer = engine.ADAPTERS["summer-breeze-history"][0]

        def fetch(public, url):
            calls.append(url)
            state = json.loads(git(self.remote, "show", "main:" + prod.TARGET))
            self.assertEqual(sum(p["lastAttempt"] == self.day.isoformat()
                                 for p in state["pages"].values()), 1)
            if url == graspop:
                return '<a href="/en/history/2024">2024</a>'
            raise TimeoutError("second origin held")

        # Fixture only: do not activate the overlapping Summer Breeze host
        # in production. Two distinct origins must share the same daily cap.
        with patch.object(prod, "ACTIVE_ADAPTERS",
                          {"graspop-history", "summer-breeze-history"}):
            first = self.run_cycle(fetch)
            self.assertEqual(first["requestsAttempted"], 1)
            self.assertEqual(calls, [graspop])
            head = git(self.remote, "rev-parse", "main")
            repeated = self.run_cycle(fetch)
            self.assertEqual((repeated["requestsAttempted"],
                              repeated["committedCheckpoints"]), (0, 0))
            self.assertEqual(git(self.remote, "rev-parse", "main"), head)
            self.day += dt.timedelta(days=1)
            held = self.run_cycle(fetch)
            self.assertEqual(calls, [graspop, summer])
            self.assertEqual((held["requestsAttempted"],
                              held["committedCheckpoints"]), (1, 1))
            self.assertTrue(held["privatePersistenceVerified"])
            head = git(self.remote, "rev-parse", "main")
            repeated = self.run_cycle(fetch)
            self.assertEqual((repeated["requestsAttempted"],
                              repeated["committedCheckpoints"]), (0, 0))
            self.assertEqual(git(self.remote, "rev-parse", "main"), head)
            self.day += dt.timedelta(days=1)
            result = self.run_cycle(lambda public, url:
                '<h2>Played AT GMM in 2024</h2><ul><li>Example</li></ul>')
            self.assertEqual((result["requestsAttempted"], result["observedLabels"],
                              result["admissionsAdded"]), (1, 1, 0))
            self.assertFalse(result["publicationAllowed"])

    def test_party_san_natural_rotation_and_private_roster(self):
        path = self.public / engine.REGISTRY
        config = json.loads(path.read_text())
        config["festivals"].append({"slug":"party-san", "name":"Party.San",
                                    "country":"Germany", "adapter":"party-san-history"})
        path.write_text(json.dumps(config))
        git(self.public, "add", engine.REGISTRY)
        git(self.public, "commit", "-m", "fixture: second active archive")
        self.pub_base = git(self.public, "rev-parse", "HEAD")
        # No mock of the active adapter configuration. This checks the
        # actual production allowlist, scheduler and Git checkpoint together.
        graspop = engine.ADAPTERS["graspop-history"][0]
        party = engine.ADAPTERS["party-san-history"][0]
        documents = {
            graspop: '<a href="/en/history/2024">2024</a><a href="/en/history/2025">2025</a>',
            graspop+"/2024": '<h2>Played AT GMM in 2024</h2><ul><li>Example A</li></ul>',
            graspop+"/2025": '<h2>Played AT GMM in 2025</h2><ul><li>Example B</li></ul>',
            party: '<a href="/en/history/2025">2025</a>',
            party+"/2025": '<a href="/en/history/bands-2025">Bands</a>',
            party+"/bands-2025": (
                '<div class="card"><div class="card-body"><h3><a href="/en/banddetail/2025-example">Example C</a></h3>'
                '</div><div>Style: Death Metal<br>added on: 01.01.2025</div></div>'
                '<div class="card"><div class="card-body"><h3><a href="/en/banddetail/2025-cancelled">Cancelled</a></h3>'
                '</div><div>Style: Death Metal<br>has canceled</div></div>'),
        }
        calls = []
        def fetch(public, url):
            state = json.loads(git(self.remote, "show", "main:" + prod.TARGET))
            self.assertEqual(state["pages"][url]["status"], "held")
            self.assertEqual(sum(p["lastAttempt"] == self.day.isoformat()
                                 for p in state["pages"].values()), 1)
            calls.append(url)
            return documents[url]
        for offset in range(6):
            if offset:
                self.day += dt.timedelta(days=1)
            result = self.run_cycle(fetch)
            self.assertEqual((result["requestsAttempted"], result["admissionsAdded"]), (1, 0))
            self.assertFalse(result["publicationAllowed"])
            self.assertTrue(result["privatePersistenceVerified"])
            self.assertEqual(self.run_cycle(fetch)["requestsAttempted"], 0)
        self.assertEqual(calls, [graspop, party, graspop+"/2024", party+"/2025",
                                 graspop+"/2025", party+"/bands-2025"])
        state = json.loads(git(self.remote, "show", "main:" + prod.TARGET))
        self.assertEqual(state["pages"][party+"/bands-2025"]["snapshots"][0]["names"], ["Example C"])
        self.assertEqual(result["observedLabels"], 3)
        self.assertEqual(result["reviewCounts"], {"new_archive_candidate":3})
        self.assertFalse(state["admissionAllowed"])

    def test_alcatraz_natural_rotation_and_durable_multi_edition_checkpoint(self):
        path = self.public / engine.REGISTRY
        config = json.loads(path.read_text())
        config["festivals"].extend([
            {"slug": "party-san", "name": "Party.San", "country": "Germany", "adapter": "party-san-history"},
            {"slug": "alcatraz", "name": "Alcatraz", "country": "Belgium", "adapter": "alcatraz-history"},
        ])
        path.write_text(json.dumps(config))
        git(self.public, "add", engine.REGISTRY)
        git(self.public, "commit", "-m", "fixture: three protected archive origins")
        self.pub_base = git(self.public, "rev-parse", "HEAD")
        alcatraz = engine.ADAPTERS["alcatraz-history"][0]
        graspop = engine.ADAPTERS["graspop-history"][0]
        party = engine.ADAPTERS["party-san-history"][0]

        def card(year, names):
            return (f'<div class="card-body"><h2 class="card-title">{year}</h2>'
                    f'<p class="card-text small">{names}</p></div>')

        documents = {
            alcatraz: card(2008, "Shared / Old Band") + card(2025, "Shared / Other Band")
                      + card(2020, "") + card(2026, "Current One / Current Two"),
            graspop: '<a href="/en/history/2024">2024</a>',
            party: '<a href="/en/history/2025">2025</a>',
            graspop+"/2024": '<h2>Played AT GMM in 2024</h2><ul><li>Graspop Band</li></ul>',
            party+"/2025": '<a href="/en/history/bands-2025">Bands</a>',
        }
        calls = []

        def fetch(public, url):
            reserved = json.loads(git(self.remote, "show", "main:" + prod.TARGET))
            self.assertEqual(reserved["pages"][url]["status"], "held")
            self.assertEqual(sum(p["lastAttempt"] == self.day.isoformat()
                                 for p in reserved["pages"].values()), 1)
            calls.append(url)
            return documents[url]

        for offset, expected in enumerate([alcatraz, graspop, party, graspop+"/2024", party+"/2025"]):
            if offset:
                self.day += dt.timedelta(days=1)
            result = self.run_cycle(fetch)
            self.assertEqual(calls[-1], expected)
            self.assertEqual(result["requestsAttempted"], 1)
            self.assertEqual(result["reviewedSources"], 3)
            self.assertEqual(result["admissionsAdded"], 0)
            self.assertFalse(result["publicationAllowed"])
            self.assertFalse(result["eventPublicationAllowed"])
            self.assertTrue(result["privatePersistenceVerified"])
            if not offset:
                # The actual private Git remote contains both years after one page.
                self.assertEqual(result["observedLabels"], 4)
                self.assertEqual(result["distinctObservedReferences"], 3)
                self.assertEqual(result["currentRosterPages"], 1)
                self.assertEqual(result["currentRosterEditions"], 2)
                self.assertEqual(result["currentRosterLabels"], 4)
                self.assertEqual(result["currentRosterReferences"], 3)
                self.assertEqual(result["currentReferenceCounts"], {"new_archive_candidate": 3})
                self.assertEqual(result["committedCheckpoints"], 2)
            before = git(self.remote, "rev-parse", "main")
            repeated = self.run_cycle(fetch)
            self.assertEqual((repeated["requestsAttempted"], repeated["committedCheckpoints"]), (0, 0))
            self.assertEqual(git(self.remote, "rev-parse", "main"), before)
        self.assertEqual(len(calls), 5)
        state = json.loads(git(self.remote, "show", "main:" + prod.TARGET))
        self.assertEqual(state["pages"][alcatraz]["snapshots"][0]["editions"],
                         {"2008": ["Shared", "Old Band"], "2025": ["Shared", "Other Band"]})
        self.assertEqual(result["observedLabels"], 5)
        self.assertEqual(result["distinctObservedReferences"], 4)
        self.assertEqual(result["currentRosterReferences"], 4)
        self.assertEqual(result["currentRosterEditions"], 3)
        self.assertFalse(state["admissionAllowed"])
        self.assertEqual(git(self.remote, "show", "main:automation/concerts/intake/existing.json"),
                         '{"protected":true}')

    def test_workflow_summary_uses_only_aggregate_current_counters(self):
        import textwrap
        workflow = (Path(__file__).resolve().parents[1] /
                    ".github/workflows/music-festival-archive-collection.yml").read_text()
        snippet = textwrap.dedent(workflow.split(
            "<<'PY' | tee -a \"$GITHUB_STEP_SUMMARY\"\n", 1)[1].split("\n          PY", 1)[0])
        self.run_cycle(lambda *_: '<a href="/en/history/2024">2024</a>')
        self.day += dt.timedelta(days=1)
        result = self.run_cycle(lambda *_: '<h2>Played AT GMM in 2024</h2><ul><li>Private Fixture Label</li></ul>')
        self.assertNotIn("Private Fixture Label", json.dumps(result))
        path = Path(self.temp.name) / "summary.json"
        path.write_text(json.dumps(result))
        import sys
        output = subprocess.check_output([sys.executable, "-c", snippet, str(path)], text=True)
        self.assertIn("currentRosterReferences: 1", output)
        self.assertIn("current_new_archive_candidate: 1", output)
        self.assertNotIn("Private Fixture Label", output)

    def test_aggregate_hold_diagnostics_without_replay(self):
        def rate_limit(*args):
            raise engine.ArchiveTransportHeld("http_rate_limit")
        first = self.run_cycle(rate_limit)
        self.assertEqual(first["attemptOutcomes"], {"http_rate_limit":1})
        self.assertIsNone(first["noRequestReason"])
        self.assertEqual(first["committedCheckpoints"], 1)
        repeated = self.run_cycle(lambda *args: self.fail("must not fetch"))
        self.assertEqual(repeated["attemptOutcomes"], {})
        self.assertEqual(repeated["noRequestReason"], "daily_budget_exhausted")
        self.day += dt.timedelta(days=1)
        waiting = self.run_cycle(lambda *args: self.fail("must not fetch"))
        self.assertEqual(waiting["noRequestReason"], "no_due_pages")
        self.day += dt.timedelta(days=14)
        malformed = self.run_cycle(lambda *args: "<html>NO ROSTER</html>")
        self.assertEqual(malformed["attemptOutcomes"], {"document_held":1})
        self.assertEqual(malformed["admissionsAdded"], 0)
        self.assertFalse(malformed["publicationAllowed"])

    def test_transport_child_fixed_exit_codes(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        import sys
        class FixtureFetchHeld(ValueError):
            def __init__(self, code):
                self.code = code
                super().__init__("private diagnostic must not escape")
        target = self.public / "response.html"
        for code in engine.TRANSPORT_HOLD_CODES:
            fake_module = SimpleNamespace(FetchHeld=FixtureFetchHeld,
                                          safe_fetch=Mock(side_effect=FixtureFetchHeld(code)))
            with patch.dict(sys.modules, {"source_evidence_probe":fake_module}), \
                    patch.object(sys, "path", list(sys.path)):
                with self.assertRaises(SystemExit) as exited:
                    prod.child(engine.ADAPTERS["graspop-history"][0], target)
                self.assertEqual(exited.exception.code, 40 + engine.TRANSPORT_HOLD_CODES.index(code))
                self.assertFalse(target.exists())
                fake_module.safe_fetch.assert_called_once()
        for code in engine.TRANSPORT_HOLD_CODES:
            exit_code = 40 + engine.TRANSPORT_HOLD_CODES.index(code)
            with patch.object(prod.subprocess, "run",
                              return_value=SimpleNamespace(returncode=exit_code)):
                with self.assertRaises(engine.ArchiveTransportHeld) as caught:
                    prod.fetch_child(self.public, engine.ADAPTERS["graspop-history"][0])
                self.assertEqual(caught.exception.code, code)
        with patch.object(prod.subprocess, "run",
                          return_value=SimpleNamespace(returncode=1)):
            with self.assertRaises(engine.ArchiveTransportHeld) as caught:
                prod.fetch_child(self.public, engine.ADAPTERS["graspop-history"][0])
            self.assertEqual(caught.exception.code, "unclassified_fetch_hold")

    def test_hold_committed_once(self):
        def held(*args):
            raise TimeoutError("fixture")
        r=self.run_cycle(held)
        self.assertEqual((r["requestsAttempted"],r["committedCheckpoints"]),(1,1))
        self.assertTrue(r["privatePersistenceVerified"])
        self.assertEqual(r["attemptOutcomes"], {"transport_timeout":1})
        self.assertEqual(self.run_cycle(held)["requestsAttempted"],0)

    def test_checkpoint_deleted_is_not_recreated(self):
        self.run_cycle(lambda *args:'<a href="/en/history/2024">2024</a>')
        git(self.private,"rm",prod.TARGET)
        git(self.private,"commit","-m","unexpected deletion")
        git(self.private,"push","origin","main")
        with self.assertRaises(ValueError):
            self.run_cycle(lambda *args:self.fail("must not fetch"))

    def test_failed_reservation_no_fetch(self):
        with patch.object(prod,"persist",side_effect=ValueError("reservation refused")):
            with self.assertRaises(ValueError):
                self.run_cycle(lambda *args:self.fail("must not fetch"))


if __name__ == "__main__":
    unittest.main()
