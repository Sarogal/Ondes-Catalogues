"""Real committed snapshot, private queue and official-page fixture."""
import copy
import contextlib
import io
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts import music_concerts_durable_audit as audit
from scripts import music_concerts_durable_audit_entrypoint as entrypoint
import test_music_durable_event_preview as fixtures
from test_concerts_dynamic_existing_venue import EVENT, VENUE_ID, TODAY, page


class FreshAuditCLITests(unittest.TestCase):
    def test_workflow_entrypoint_imports_in_fresh_process(self):
        root=Path(__file__).resolve().parents[1]
        # Do not inherit PYTHONPATH or other tests' sys.path/sys.modules.
        # Nonexistent checkouts must reach snapshot validation, not import failure.
        with tempfile.TemporaryDirectory() as folder:
            public=str(Path(folder)/"public")
            private=str(Path(folder)/"private")
            result=subprocess.run([sys.executable,"-E","-s","-m",
                "scripts.music_concerts_durable_audit_entrypoint",
                "--public-repo",public,"--public-base","0"*40,
                "--private-repo",private,"--private-base","0"*40],
                cwd=root,capture_output=True,text=True,timeout=30,check=False)
        self.assertEqual(result.returncode,1)
        self.assertEqual(result.stdout,"")
        self.assertEqual(result.stderr.strip(),entrypoint.PREFIX+"snapshot_init")


class DurableConcertAuditTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.DurableEventPreviewTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.git=self.f.f
        registry={"schema":"grossesondes.concert.intake.v1","items":{
            "first":{"status":"pending_review","stableObservations":2,
                     "candidate":self.f.candidate},
            "duplicate":{"status":"pending_review","stableObservations":2,
                         "candidate":copy.deepcopy(self.f.candidate)},
            "unknown":{"status":"pending_review","stableObservations":2,
                       "candidate":{**self.f.candidate,"leadArtist":"Unrelated Band"}}}}
        self.git.priv.put(audit.match.INTAKE_REGISTRY,registry)
        self.git.priv.put("automation/concerts/approved.json",
                         {"schema":"grossesondes.concert.approvals.v1","approvals":[]})
        self.git.private_base=self.git.priv.commit()
        self.snapshot=self.git.load()

    def eligible(self, registry, catalogue, today, *, diagnostics=None):
        self.assertEqual(set(registry["items"]),{"first","duplicate"})
        return [(EVENT,self.f.candidate["date"],VENUE_ID,r["candidate"])
                for r in registry["items"].values()]

    def test_real_shadow_verification_deduplicates_and_never_writes(self):
        stages=[]
        with patch.object(audit.shadow.proposals,"eligible",side_effect=self.eligible), \
             patch.object(audit.shadow.proposals.official_source,"official_origin",
                          return_value="https://nouveau-domaine-independant.fr/"):
            result=audit.run(self.snapshot,TODAY,fetch=lambda *_:page(
                EVENT,names=["Fixture Durable Band"],genres=False), observe_stage=stages.append)
        self.assertEqual(stages,["snapshot_heads","approvals","intake_registry",
                                 "name_index","coverage","eligible_sources",
                                 "official_checks","final_heads"])
        self.assertEqual(result["coverage"]["reviewQueueRecords"],2)
        self.assertEqual(result["coverage"]["reviewQueueGroups"],1)
        self.assertEqual(result["checkedCandidates"],1)
        self.assertEqual(result["outcomes"]["durable_exact_name"],1)
        self.assertEqual(sum(result["heldReasons"].values()),0)
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertFalse(result["persistencePerformed"])
        self.assertEqual(self.git.priv.git("status","--porcelain"),"")
        self.assertEqual(self.git.pub.git("status","--porcelain"),"")

    def test_missing_or_changed_official_event_is_held(self):
        with patch.object(audit.shadow.proposals,"eligible",side_effect=self.eligible), \
             patch.object(audit.shadow.proposals.official_source,"official_origin",
                          return_value="https://nouveau-domaine-independant.fr/"):
            result=audit.run(self.snapshot,TODAY,fetch=lambda *_:page(
                EVENT,names=["Other Band"],genres=False))
        self.assertEqual(result["checkedCandidates"],1)
        self.assertEqual(result["outcomes"]["held"],1)
        self.assertEqual(result["heldReasons"]["named_bill"],1)
        self.assertEqual(sum(result["heldReasons"].values()),1)

    def test_cli_failure_has_fixed_stage_without_exception_details(self):
        argv=["audit","--public-repo","p","--public-base","p",
              "--private-repo","s","--private-base","s"]
        with patch("sys.argv",argv), patch.object(audit.shadow.storage,"Snapshot",
                side_effect=ValueError("private payload")):
            with self.assertRaises(SystemExit) as exc:
                audit.main()
        self.assertEqual(str(exc.exception),
            "Durable event audit refused; no publication; stage=snapshot_init")

    def test_unexpected_cli_exception_still_reports_fixed_stage(self):
        argv=["audit","--public-repo","p","--public-base","p",
              "--private-repo","s","--private-base","s"]
        with patch("sys.argv",argv), patch.object(audit.shadow.storage,"Snapshot",
                side_effect=AttributeError("private payload")):
            with self.assertRaises(SystemExit) as exc:
                audit.main()
        self.assertEqual(str(exc.exception),entrypoint.PREFIX+"snapshot_init")

    def test_entrypoint_never_exposes_unexpected_exception(self):
        for exc,expected in [(AttributeError("private payload"),"attribute_error"),
                             (SystemExit("private payload"),"system_exit")]:
            stderr=io.StringIO()
            with patch.object(audit,"main",side_effect=exc), contextlib.redirect_stderr(stderr):
                self.assertEqual(entrypoint.main(),1)
            self.assertEqual(stderr.getvalue(),"audit_entrypoint=execution:"+expected+"\n")
        stderr=io.StringIO()
        with patch.object(audit,"main",side_effect=SystemExit(entrypoint.PREFIX+"coverage")), \
             contextlib.redirect_stderr(stderr):
            self.assertEqual(entrypoint.main(),1)
        self.assertEqual(stderr.getvalue(),entrypoint.PREFIX+"coverage\n")

    def test_budget_and_no_write_workflow(self):
        with self.assertRaises(ValueError):
            audit.run(self.snapshot,TODAY,limit=9)
        workflow=(Path(__file__).resolve().parents[1]/".github/workflows/music-concerts-durable-audit.yml").read_text()
        self.assertIn("contents: read",workflow)
        self.assertIn("GROSSES_ONDES_INTAKE_READ_TOKEN",workflow)
        self.assertNotIn("WRITE_TOKEN",workflow)
        self.assertNotIn("contents: write",workflow)
        self.assertIn('"archive_name_match_only"', workflow)
        self.assertIn('"editorial_name_match_only"', workflow)
        self.assertNotIn("upload-artifact",workflow)
        self.assertIn("grep -Ex",workflow)
        self.assertIn("python -m scripts.music_concerts_durable_audit_entrypoint",workflow)
        self.assertNotIn('cat "$RUNNER_TEMP/music-event-audit-error.log"',workflow)
        self.assertLess(workflow.index("group: grossesondes-concerts-public-private-intake"),
                        workflow.index("group: ondes-cloud-publication"))


    def test_ordinary_replay_reasons_are_fixed_and_never_relax_hold(self):
        cases = (
            ("official_event_content: Source admission: visible detail: city_or_exact_footer_address_missing", "ordinary_visible_address"),
            ("official_event_content: Source admission: visible detail: unique_date_bill_genre_room_card_missing", "ordinary_visible_card"),
            ("official_event_content: Source admission: visible detail: primary_date_missing_or_ambiguous", "ordinary_visible_date"),
            ("official_event_content: Source admission: unique first-party music event not found: event_date_mismatch", "ordinary_structured_identity"),
            ("official_event_content: Source admission: unique first-party music event not found: named_bill_missing_or_ambiguous", "ordinary_structured_bill"),
            ("publisher_recheck: confidential URL or name", "ordinary_publisher_recheck"),
            ("fresh bill does not contain the observed headliner or verified tour title", "ordinary_headliner"),
            ("official_event_content: Source admission: visible detail: confidential URL or name", "ordinary_replay"),
        )
        for message, reason in cases:
            with self.subTest(reason=reason), \
                 patch.object(audit.shadow.proposals,"eligible",side_effect=self.eligible), \
                 patch.object(audit.shadow.proposals.official_source,"official_origin",
                              return_value="https://nouveau-domaine-independant.fr/"), \
                 patch.object(audit.shadow.verified,"individual_event_nodes",return_value=[]), \
                 patch.object(audit.shadow.proposals,"propose",side_effect=ValueError(message)):
                report=audit.run(self.snapshot,TODAY,fetch=lambda *_:"fixture")
                self.assertEqual(report["outcomes"]["held"],1)
                self.assertEqual(report["heldReasons"][reason],1)
                self.assertEqual(sum(report["heldReasons"].values()),1)
                self.assertNotIn("confidential URL or name",repr(report))
                self.assertFalse(report["eventPublicationAllowed"])
                self.assertFalse(report["persistencePerformed"])
        workflow=(Path(__file__).resolve().parents[1]/".github/workflows/music-concerts-durable-audit.yml").read_text()
        for stage in audit.shadow.ORDINARY_REPLAY_STAGES:
            self.assertIn('"'+stage+'"',workflow)
        self.assertEqual(self.git.priv.git("status","--porcelain"),"")
        self.assertEqual(self.git.pub.git("status","--porcelain"),"")

    def test_archive_only_is_measured_but_not_covered_or_published(self):
        import json
        name = "Akercocke"
        storage = audit.shadow.storage.storage
        path = storage.LICENSED_HELLFEST_PATH
        self.git.pub.put(storage.FESTIVAL_HISTORY_PATH,
                         {"schema": 2, "knownFestivals": []})
        self.git.pub.put(path, json.loads(
            (Path(__file__).resolve().parents[1] / path).read_text()))
        self.git.public_base = self.git.pub.commit()
        self.f.candidate["leadArtist"] = name
        self.git.priv.put(audit.match.INTAKE_REGISTRY, {
            "schema": "grossesondes.concert.intake.v1", "items": {
                key: {"status": "pending_review", "stableObservations": 2,
                      "candidate": copy.deepcopy(self.f.candidate)}
                for key in ("first", "duplicate")}})
        self.git.private_base = self.git.priv.commit()
        self.snapshot = self.git.load()
        with patch.object(audit.shadow.proposals, "eligible", side_effect=self.eligible), \
             patch.object(audit.shadow.proposals.official_source, "official_origin",
                          return_value="https://nouveau-domaine-independant.fr/"):
            result = audit.run(self.snapshot, TODAY, fetch=lambda *_: page(
                EVENT, names=[name, "Unknown Opener"], genres=False))
        self.assertEqual(result["checkedCandidates"], 1)
        self.assertEqual(result["outcomes"]["archive_name_match_only"], 1)
        self.assertEqual(result["outcomes"]["durable_exact_name"], 0)
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertFalse(result["persistencePerformed"])
        self.assertEqual(self.git.priv.git("status","--porcelain"),"")
        self.assertEqual(self.git.pub.git("status","--porcelain"),"")

    def test_editorial_only_is_aggregated_without_exposing_identity(self):
        import datetime as dt
        import json
        storage = audit.shadow.storage.storage
        path = storage.MANUAL_EDITORIAL_ADMISSIONS_PATH
        self.git.pub.put(storage.FESTIVAL_HISTORY_PATH, {"schema": 2, "knownFestivals": []})
        self.git.pub.put(path, json.loads((Path(__file__).resolve().parents[1] / path).read_text()))
        self.git.public_base = self.git.pub.commit()
        self.f.candidate["leadArtist"] = "UDDU"
        self.git.priv.put(audit.match.INTAKE_REGISTRY, {
            "schema": "grossesondes.concert.intake.v1", "items": {
                key: {"status": "pending_review", "stableObservations": 2,
                      "candidate": copy.deepcopy(self.f.candidate)}
                for key in ("first", "duplicate")}})
        self.git.private_base = self.git.priv.commit()
        self.snapshot = self.git.load()
        with patch.object(audit.shadow.proposals, "eligible", side_effect=self.eligible), \
             patch.object(audit.shadow.proposals.official_source, "official_origin",
                          return_value="https://nouveau-domaine-independant.fr/"):
            result = audit.run(self.snapshot, dt.date(2026, 12, 20), fetch=lambda *_: page(
                EVENT, names=["UDDU", "Unknown Opener"], genres=False))
        self.assertEqual(result["checkedCandidates"], 1)
        self.assertEqual(result["outcomes"]["editorial_name_match_only"], 1)
        self.assertEqual(result["outcomes"]["archive_name_match_only"], 0)
        self.assertEqual(result["outcomes"]["durable_exact_name"], 0)
        self.assertNotIn("UDDU", repr(result))
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertFalse(result["persistencePerformed"])
        self.assertEqual(self.git.priv.git("status", "--porcelain"), "")
        self.assertEqual(self.git.pub.git("status", "--porcelain"), "")
