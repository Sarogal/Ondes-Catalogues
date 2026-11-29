"""Offline adversarial checks of the one-field historical Pages release gate."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ptitesondes_pages_release_gate import pages_pending_momo_only


def fixture():
    original = {
        "id": "bordeaux-momo-enfant-peche-2027-01-21",
        "source_url": "https://www.opera-bordeaux.com/famille-orchestre-momo-lenfant-peche-86301",
        "date_start": "2027-01-21", "date_end": "2027-01-22",
        "time": "21 janv. 19:00 ; 22 janv. 14:30 (scolaires) et 19:00",
        "title": "Momo, l'enfant pêche",
    }
    after = dict(original, time="21 janv. 19:00 ; 22 janv. 19:00")
    others = [{"id": "old-" + str(i), "title": "unchanged"} for i in range(100)]
    prior = {"sorties.json": {"version": 3, "updated_at": "2026-11-09",
                              "events": [original, *others]},
             "lieux.json": {"version": 1, "places": []}}
    current = copy.deepcopy(prior)
    current["sorties.json"]["events"][0] = after
    return current, prior


class MomoPagesReleaseGateTests(unittest.TestCase):
    def test_approved_single_field_correction_is_only_exception(self):
        git, pages = fixture()
        self.assertTrue(pages_pending_momo_only(git, pages))
        self.assertFalse(pages_pending_momo_only(git, git))
        self.assertFalse(pages_pending_momo_only(pages, git))

    def test_no_arbitrary_history_changes_or_wider_published_differences(self):
        git, pages = fixture()
        variants = []
        alter = copy.deepcopy(pages)
        alter["sorties.json"]["events"][1]["title"] = "unexpected"
        variants.append(alter)
        alter = copy.deepcopy(pages)
        alter["sorties.json"]["events"][0]["title"] = "different"
        variants.append(alter)
        alter = copy.deepcopy(pages)
        alter["sorties.json"]["events"][0]["source_url"] = "https://evil.example"
        variants.append(alter)
        alter = copy.deepcopy(pages)
        alter["sorties.json"]["events"][0]["time"] = "22 janv. 19:00"
        variants.append(alter)
        alter = copy.deepcopy(pages)
        alter["sorties.json"]["updated_at"] = "2026-11-08"
        variants.append(alter)
        alter = copy.deepcopy(pages)
        alter["lieux.json"]["version"] = 2
        variants.append(alter)
        alter = copy.deepcopy(pages)
        alter["sorties.json"]["events"] = alter["sorties.json"]["events"][:-1]
        variants.append(alter)
        alter = copy.deepcopy(pages)
        alter["sorties.json"]["events"].append(copy.deepcopy(
            alter["sorties.json"]["events"][0]))
        variants.append(alter)
        for candidate in variants:
            with self.subTest(variant=variants.index(candidate)):
                self.assertFalse(pages_pending_momo_only(git, candidate))


class GPSPagesReleaseGateTests(unittest.TestCase):
    def setUp(self):
        from ptitesondes_catalogue_geo_correction_preview import digest
        from ptitesondes_historical_gps_ledger import empty_ledger
        from test_ptitesondes_catalogue_geo_correction_preview import DAY, fixture as geo_fixture
        doc, _, _ = geo_fixture()
        self.old = doc["events"][0]
        doc["updated_at"] = "2026-11-26T08:00:00+01:00"
        doc["events"] += [{"id": "other-" + str(i)} for i in range(100)]
        self.pages = {"sorties.json": doc, "lieux.json": {"version": 1, "places": []}}
        self.git = copy.deepcopy(self.pages)
        self.geo = dict(lat=44.5, lng=2.25, geo_precision="venue", geo_verified_at=DAY.isoformat())
        self.new = dict(self.old, **self.geo)
        self.git["sorties.json"]["events"][0] = self.new
        self.git["sorties.json"]["updated_at"] = "2026-11-26T09:00:00+01:00"
        self.ledger = empty_ledger()
        self.ledger["repairs"][self.old["id"]] = dict(
            before_sha256=digest(self.old), after_sha256=digest(self.new), geo=self.geo)

    def test_retry_exact_committed_gps_repair_only(self):
        from ptitesondes_pages_release_gate import pages_pending_gps_only
        self.assertTrue(pages_pending_gps_only(self.git, self.pages, self.ledger))
        self.assertFalse(pages_pending_gps_only(self.git, self.git, self.ledger))
        self.assertFalse(pages_pending_gps_only(self.pages, self.git, self.ledger))

    def test_no_retry_when_ledger_or_other_fields_disagree(self):
        from ptitesondes_pages_release_gate import pages_pending_gps_only
        variants = []
        for key, value in (("title", "Other"), ("lat", 45), ("geo_verified_at", "2026-11-25")):
            git = copy.deepcopy(self.git)
            git["sorties.json"]["events"][0][key] = value
            variants.append(git)
        git = copy.deepcopy(self.git)
        git["sorties.json"]["events"].append({"id":"extra"})
        variants.append(git)
        git = copy.deepcopy(self.git)
        git["lieux.json"]["version"] = 2
        variants.append(git)
        git = copy.deepcopy(self.git)
        git["sorties.json"]["events"].reverse()
        variants.append(git)
        for variant in variants:
            self.assertFalse(pages_pending_gps_only(variant, self.pages, self.ledger))
        ledger = copy.deepcopy(self.ledger)
        ledger["repairs"][self.old["id"]]["before_sha256"] = "0" * 64
        self.assertFalse(pages_pending_gps_only(self.git, self.pages, ledger))
        self.assertFalse(pages_pending_gps_only(self.git, self.pages,
                         {"schema": self.ledger["schema"], "repairs": {}}))


class PublisherAppendReceiptTests(unittest.TestCase):
    def setUp(self):
        import json
        root = Path(__file__).resolve().parents[1] / "docs" / "ptitesondes"
        self.before = {name: json.loads((root / name).read_text(encoding="utf-8"))
                       for name in ("sorties.json", "lieux.json")}
        self.after = copy.deepcopy(self.before)
        self.after["sorties.json"]["events"].append(
            dict(self.after["sorties.json"]["events"][-1], id="receipt-fixture-only-new-event"))
        from datetime import datetime, timedelta
        self.after["sorties.json"]["updated_at"] = (datetime.fromisoformat(self.before["sorties.json"]["updated_at"]) + timedelta(seconds=1)).isoformat()

    def test_exact_pair_receipt_only(self):
        from ptitesondes_pages_release_gate import make_receipt, pages_pending_publisher_append
        receipt = make_receipt(self.before, self.after)
        self.assertIsNotNone(receipt)
        self.assertTrue(pages_pending_publisher_append(self.after, self.before, receipt))
        self.assertFalse(pages_pending_publisher_append(self.after, self.after, receipt))
        self.assertFalse(pages_pending_publisher_append(self.before, self.after, receipt))
        self.assertFalse(pages_pending_publisher_append(self.after, self.before, None))
        self.assertFalse(pages_pending_publisher_append(self.after, self.before, dict(receipt, after_sha256="0" * 64)))
        self.assertFalse(pages_pending_publisher_append(self.after, self.before, dict(receipt, extra=True)))
        changed = copy.deepcopy(self.after)
        changed["sorties.json"]["events"][-1]["title"] = "Unapproved replacement"
        self.assertFalse(pages_pending_publisher_append(changed, self.before, receipt))

    def test_receipt_cannot_authorize_old_record_mutation_or_deletion(self):
        from ptitesondes_pages_release_gate import make_receipt
        for kind in ("delete", "mutate", "duplicate", "rewind"):
            after = copy.deepcopy(self.after)
            if kind == "delete":
                del after["sorties.json"]["events"][0]
            elif kind == "mutate":
                after["sorties.json"]["events"][0]["title"] = "Unexpected change"
            elif kind == "duplicate":
                after["sorties.json"]["events"].append(after["sorties.json"]["events"][0])
            else:
                after["sorties.json"]["updated_at"] = "2020-01-01T00:00:00+01:00"
            self.assertIsNone(make_receipt(self.before, after), kind)

    def test_release_status_and_no_receipt_fallback(self):
        import json
        import tempfile
        from ptitesondes_pages_release_gate import make_receipt, status
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, doc in self.after.items():
                (root / name).write_text(json.dumps(doc), encoding="utf-8")
            receipt = root / "receipt.json"
            read = lambda url, _: self.before[url.rsplit("/", 1)[-1]]
            self.assertEqual(status(read, root, root / "no-ledger.json", receipt), "unexpected_difference")
            receipt.write_text(json.dumps(make_receipt(self.before, self.after)), encoding="utf-8")
            self.assertEqual(status(read, root, root / "no-ledger.json", receipt), "approved_publisher_append")
            receipt.write_text("invalid json", encoding="utf-8")
            self.assertEqual(status(read, root, root / "no-ledger.json", receipt), "unexpected_difference")

    def test_replay_does_not_reopen_private_intake(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/ptitesondes-cloud-sync.yml").read_text()
        for name in ("Prévalidation publique indépendante des lieux permanents",
                     "Lire, contrôler et fusionner sans écriture distante"):
            step = workflow.split("- name: " + name, 1)[1].split("- name:", 1)[0]
            self.assertIn("steps.history_pages.outputs.replay != 'true'", step)
        archive = workflow.split("- name: Archiver le nouveau catalogue dans Git", 1)[1].split("- name:", 1)[0]
        self.assertLess(archive.index("--record-publisher-append"), archive.index("git commit"))
        self.assertIn("steps.decision.outputs.deploy == 'true'", archive)


class BoundedHistoryTests(PublisherAppendReceiptTests):
    def chain(self):
        from datetime import datetime, timedelta
        from ptitesondes_pages_release_gate import make_receipt
        latest = copy.deepcopy(self.after)
        latest["sorties.json"]["events"].append(
            dict(latest["sorties.json"]["events"][-1], id="history-second-event"))
        latest["sorties.json"]["updated_at"] = (
            datetime.fromisoformat(latest["sorties.json"]["updated_at"])
            + timedelta(seconds=1)).isoformat()
        return latest, [(self.after, latest, make_receipt(self.after, latest), None),
                        (self.before, self.after, make_receipt(self.before, self.after), None)]

    def test_two_exact_receipts_recover_multiple_versions(self):
        from ptitesondes_pages_release_gate import pages_pending_verified_history as check
        latest, chain = self.chain()
        self.assertTrue(check(latest, self.before, chain))
        self.assertFalse(check(latest, self.before, chain[:1]))
        self.assertFalse(check(latest, self.before, list(reversed(chain))))
        self.assertFalse(check(latest, latest, chain))

    def test_missing_wrong_receipt_and_gap_rejected(self):
        from ptitesondes_pages_release_gate import pages_pending_verified_history as check
        latest, chain = self.chain()
        before, after, receipt, ledger = chain[1]
        for bad in (None, dict(receipt, before_sha256="0" * 64), chain[0][2]):
            self.assertFalse(check(latest, self.before, [chain[0], (before, after, bad, ledger)]))
        mutated = copy.deepcopy(after)
        mutated["sorties.json"]["events"][0]["title"] = "unapproved"
        self.assertFalse(check(latest, self.before, [chain[0], (before, mutated, receipt, ledger)]))

    def test_unapproved_intermediate_changes_not_bypassed(self):
        from ptitesondes_pages_release_gate import pages_pending_verified_history as check
        latest, chain = self.chain()
        changed = copy.deepcopy(self.before)
        changed["sorties.json"]["events"][0]["title"] = "unapproved"
        self.assertFalse(check(latest, changed, [chain[0], (changed, self.after, None, None)]))

    def test_history_exceptions_fail_closed(self):
        from ptitesondes_pages_release_gate import pages_pending_verified_history as check
        import subprocess
        def broken():
            raise subprocess.CalledProcessError(128, "git")
            yield
        latest, _ = self.chain()
        self.assertFalse(check(latest, self.before, broken()))

    def mixed_pair(self):
        from datetime import datetime, timedelta
        from ptitesondes_pages_release_gate import make_mixed_receipt
        gps = GPSPagesReleaseGateTests()
        gps.setUp()
        gps.pages["lieux.json"] = copy.deepcopy(self.before["lieux.json"])
        gps.git["lieux.json"] = copy.deepcopy(self.before["lieux.json"])
        latest = copy.deepcopy(gps.git)
        latest["sorties.json"]["events"].append({"id": "same-commit-append"})
        latest["sorties.json"]["updated_at"] = (
            datetime.fromisoformat(latest["sorties.json"]["updated_at"])
            + timedelta(seconds=1)).isoformat()
        receipt = make_mixed_receipt(gps.pages, latest, gps.ledger)
        return gps.pages, latest, gps.ledger, receipt

    def test_exact_same_commit_append_and_gps_receipt(self):
        from ptitesondes_pages_release_gate import (make_receipt,
            pages_pending_publisher_mixed as check, pages_pending_verified_history)
        old, latest, ledger, receipt = self.mixed_pair()
        self.assertIsNotNone(receipt)
        self.assertIsNone(make_receipt(old, latest))
        self.assertTrue(check(latest, old, receipt, ledger))
        self.assertTrue(pages_pending_verified_history(latest, old,
                            [(old, latest, receipt, ledger)]))
        self.assertFalse(check(latest, old, receipt, None))
        self.assertFalse(check(latest, old, None, ledger))
        self.assertFalse(check(latest, old, dict(receipt, ledger_sha256="0"*64), ledger))

    def test_mixed_receipt_never_allows_unapproved_changes(self):
        from ptitesondes_pages_release_gate import make_mixed_receipt
        old, latest, ledger, receipt = self.mixed_pair()
        for mode in ("mutate", "delete", "duplicate", "wrong_gps", "rewind"):
            bad = copy.deepcopy(latest)
            rows = bad["sorties.json"]["events"]
            if mode == "mutate":
                rows[1]["title"] = "unapproved"
            elif mode == "delete":
                del rows[1]
            elif mode == "duplicate":
                rows.append(copy.deepcopy(rows[0]))
            elif mode == "wrong_gps":
                rows[0]["lat"] = 44.6
            else:
                bad["sorties.json"]["updated_at"] = "2020-01-01T00:00:00+01:00"
            self.assertIsNone(make_mixed_receipt(old, bad, ledger), mode)
        self.assertIsNone(make_mixed_receipt(old, latest, {"schema": ledger["schema"], "repairs": {}}))

    def test_status_replays_mixed_pair_only_with_exact_receipt_and_ledger(self):
        import json
        import tempfile
        from ptitesondes_pages_release_gate import status
        old, latest, ledger, receipt = self.mixed_pair()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, doc in latest.items():
                (root / name).write_text(json.dumps(doc), encoding="utf-8")
            proof, gps = root / "receipt", root / "ledger"
            proof.write_text(json.dumps(receipt), encoding="utf-8")
            gps.write_text(json.dumps(ledger), encoding="utf-8")
            read = lambda url, _: old[url.rsplit("/", 1)[-1]]
            self.assertEqual(status(read, root, gps, proof), "approved_publisher_append")
            proof.unlink()
            self.assertEqual(status(read, root, gps, proof), "unexpected_difference")

    def test_mixed_sequence_gps_then_append(self):
        from datetime import datetime, timedelta
        from ptitesondes_pages_release_gate import pages_pending_verified_history as check, make_receipt
        gps = GPSPagesReleaseGateTests()
        gps.setUp()
        # Use the real validated permanent-place document for every snapshot.
        gps.pages["lieux.json"] = copy.deepcopy(self.before["lieux.json"])
        gps.git["lieux.json"] = copy.deepcopy(self.before["lieux.json"])
        latest = copy.deepcopy(gps.git)
        latest["sorties.json"]["events"].append({"id": "later-append"})
        latest["sorties.json"]["updated_at"] = (
            datetime.fromisoformat(latest["sorties.json"]["updated_at"])
            + timedelta(seconds=1)).isoformat()
        receipt = make_receipt(gps.git, latest)
        self.assertIsNotNone(receipt)
        chain = [(gps.git, latest, receipt, gps.ledger),
                 (gps.pages, gps.git, None, gps.ledger)]
        self.assertTrue(check(latest, gps.pages, chain))
        self.assertFalse(check(latest, gps.pages, [chain[0], (gps.pages, gps.git, None, None)]))

    def test_real_git_history_reads_receipts_at_each_commit(self):
        import json
        import os
        import subprocess
        import tempfile
        from ptitesondes_pages_release_gate import git_transitions, pages_pending_verified_history as check
        latest, chain = self.chain()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def git(*args):
                subprocess.run(["git", "-C", folder, *args], check=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=15)
            git("init")
            git("config", "user.email", "fixture@example.invalid")
            git("config", "user.name", "Offline fixture")
            docs = root / "docs" / "ptitesondes"
            docs.mkdir(parents=True)
            reviews = root / "reviews"
            reviews.mkdir()
            receipt = reviews / "ptitesondes-pages-publisher-receipt.json"

            def commit(pair, proof, message):
                for name, doc in pair.items():
                    (docs / name).write_text(json.dumps(doc), encoding="utf-8")
                if proof is not None:
                    receipt.write_text(json.dumps(proof), encoding="utf-8")
                git("add", ".")
                git("commit", "-m", message)

            commit(self.before, None, "baseline")
            commit(self.after, chain[1][2], "first verified append")
            commit(latest, chain[0][2], "second verified append")
            (root / "unrelated").write_text("unrelated", encoding="utf-8")
            git("add", ".")
            git("commit", "-m", "unrelated change")
            previous = Path.cwd()
            try:
                os.chdir(root)
                self.assertTrue(check(latest, self.before, git_transitions()))
                self.assertTrue(check(latest, self.after, git_transitions()))
                self.assertFalse(check(latest, dict(self.before, **{"lieux.json": {}}),
                                       git_transitions()))
            finally:
                os.chdir(previous)

    def test_status_uses_history_only_when_exact_chain_is_available(self):
        import json
        import tempfile
        from ptitesondes_pages_release_gate import status
        latest, chain = self.chain()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, doc in latest.items():
                (root / name).write_text(json.dumps(doc), encoding="utf-8")
            read = lambda url, _: self.before[url.rsplit("/", 1)[-1]]
            self.assertEqual(status(read, root, root / "no-ledger", root / "no-receipt",
                                    history=lambda: iter(chain)), "approved_publisher_history")
            self.assertEqual(status(read, root, root / "no-ledger", root / "no-receipt",
                                    history=lambda: iter(chain[:1])), "unexpected_difference")


class TransientPagesGateTests(unittest.TestCase):
    def test_503_on_second_file_restarts_complete_pair(self):
        from unittest.mock import Mock
        from urllib.error import HTTPError
        from ptitesondes_pages_release_gate import read_pages_pair, ORIGIN, LIMITS
        calls = []
        first, second = list(LIMITS)
        def read(url, limit):
            calls.append((url, limit))
            if len(calls) == 2:
                raise HTTPError(url, 503, "unavailable", {}, None)
            return {"attempt": len(calls)}
        pause = Mock()
        self.assertEqual(read_pages_pair(read, pause),
                         {first: {"attempt": 3}, second: {"attempt": 4}})
        self.assertEqual(calls, [(ORIGIN + name, LIMITS[name])
                                 for name in (first, second, first, second)])
        pause.assert_called_once_with(5)

    def test_repeated_transient_failure_is_bounded_and_fail_closed(self):
        from unittest.mock import Mock, call
        from urllib.error import HTTPError
        from ptitesondes_pages_release_gate import read_pages_pair, ORIGIN
        read = Mock(side_effect=HTTPError(ORIGIN, 503, "unavailable", {}, None))
        pause = Mock()
        with self.assertRaises(HTTPError):
            read_pages_pair(read, pause)
        self.assertEqual(read.call_count, 4)
        self.assertEqual(pause.call_args_list, [call(5), call(15), call(30)])

    def test_non_transient_http_and_invalid_payload_never_retried(self):
        from unittest.mock import Mock
        from urllib.error import HTTPError
        from ptitesondes_pages_release_gate import read_pages_pair, ORIGIN
        for error in (HTTPError(ORIGIN, 404, "missing", {}, None),
                      HTTPError(ORIGIN, 403, "forbidden", {}, None),
                      ValueError("invalid JSON or response")):
            read = Mock(side_effect=error)
            pause = Mock()
            with self.assertRaises(type(error)):
                read_pages_pair(read, pause)
            read.assert_called_once()
            pause.assert_not_called()

    def test_recovered_transport_still_requires_exact_catalogue_proof(self):
        import json
        import tempfile
        from unittest.mock import Mock
        from urllib.error import URLError
        from ptitesondes_pages_release_gate import status
        fixture = PublisherAppendReceiptTests()
        fixture.setUp()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, doc in fixture.after.items():
                (root / name).write_text(json.dumps(doc), encoding="utf-8")
            for live, expected in ((fixture.after, "identical"),
                                   (fixture.before, "unexpected_difference")):
                calls = []
                def read(url, size):
                    calls.append(url)
                    if len(calls) == 1:
                        raise URLError("temporary failure")
                    return live[url.rsplit("/", 1)[-1]]
                pause = Mock()
                self.assertEqual(status(read, root, root / "no-ledger",
                                        root / "no-receipt", pause=pause), expected)
                pause.assert_called_once_with(5)

    def test_persistent_failure_cannot_write_release_permission(self):
        import os
        import tempfile
        from unittest.mock import patch
        from urllib.error import HTTPError
        import ptitesondes_pages_release_gate as gate
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "outputs"
            with patch.dict(os.environ, {"GITHUB_OUTPUT": str(output)}), \
                 patch.object(gate, "status", side_effect=HTTPError(
                     gate.ORIGIN, 503, "unavailable", {}, None)):
                with self.assertRaises(HTTPError):
                    gate.main()
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
