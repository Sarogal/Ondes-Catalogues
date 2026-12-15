"""Offline continuity and no-publication tests for isolated national observation."""
from datetime import date, timedelta
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from ptitesondes_national_shadow_observation import (
    CONTROLLER_SCHEMA, REPORT_RE, BATCH_RE, available_index_reports,
    controller_read, run_observation, recover_pending_index,
    summarize_private_segment_hints, GEOGRAPHIC_TERMS,
)
from ptitesondes_private_national_rotation_runner import _write_atomic_private
from ptitesondes_openagenda_public_agenda_index import SCHEMA as INDEX_SCHEMA

DAY = date(2026, 11, 21)
KEY = "oa_pk_public_key_for_offline_testing_only"


def index_doc(uid=778899):
    return {
        "schema": INDEX_SCHEMA,
        "mode": "private_index_readonly_discovery_not_admission",
        "new_agenda_candidates": [{
            "agenda_uid": uid, "agenda_slug": f"unknown-agenda-{uid}",
            "agenda_title": "Scène découverte sans liste blanche",
            "source_identity_only": True,
            "owner_verified": False, "organiser_verified": False,
            "rights_reviewed": False, "publisher_enabled": False,
        }],
        "next_cursor": [1, uid],
        "index_pass_exhausted": False,
        "publication_ready": False, "public_writes": 0,
    }


def segment_summary(*args, **kwargs):
    return {"mode": "private_research_only", "public_writes": 0,
            "publication_ready": False,
            "segment_reports_examined": 2, "segment_reports_held": 1,
            "event_slots_examined": 5}


def campaign_summary(*args, **kwargs):
    return {"public_writes": 0, "publication_ready": False,
            "finished_index_batch": False}


class NationalShadowObservationTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.campaign = Mock(side_effect=campaign_summary)
        self.segments = Mock(side_effect=segment_summary)

    def invoke(self, day=DAY, batch_id="run1", *, index=None, live=True):
        index = index or Mock(return_value=index_doc())
        result = run_observation(
            self.root, day, batch_id,
            execute_live=live, key=KEY,
            index_reader=index, campaign_runner=self.campaign,
            segment_runner=self.segments)
        return result, index

    def test_geographic_queries_discover_unknown_sources_in_fair_order(self):
        calls = []
        def geo(key, *, size, search):
            calls.append(search)
            if search == "Guyane":
                raise ValueError("private upstream failure")
            uid = 100 if search == "Guadeloupe" else 200
            return {"agendas": [
                {"uid": n, "slug": f"agenda-{n}", "title": "Source nouvelle"}
                for n in (uid, uid+1, 778899)], "after": None}
        result = run_observation(self.root, DAY, "first", execute_live=True,
            key=KEY, index_reader=Mock(return_value=index_doc()),
            campaign_runner=self.campaign, segment_runner=self.segments,
            geography_reader=geo)
        self.assertEqual(calls, list(GEOGRAPHIC_TERMS[:3]))
        self.assertEqual(result["geographic_queries_completed"], 2)
        self.assertEqual(result["geographic_queries_failed"], 1)
        self.assertEqual(result["geographic_new_agendas_unverified"], 4)
        self.assertEqual(result["public_writes"], 0)
        self.assertEqual(result["new_index_census"], 1)
        reports = list((self.root / "index" / "reports").glob("*-geo-*.json"))
        self.assertEqual(len(reports), 1)
        data = json.loads(reports[0].read_text())
        self.assertEqual([x["agenda_uid"] for x in data["new_agenda_candidates"]],
                         [100, 200, 101, 201])
        self.assertTrue(all(not x["publisher_enabled"] for x in data["new_agenda_candidates"]))
        calls.clear()
        result = run_observation(self.root, DAY, "next", execute_live=True,
            key=KEY, index_reader=Mock(return_value=index_doc()),
            campaign_runner=self.campaign, segment_runner=self.segments,
            geography_reader=geo)
        self.assertEqual(calls, list(GEOGRAPHIC_TERMS[3:6]))
        self.assertEqual(result["geographic_new_agendas_unverified"], 0)
        self.assertEqual(len(list((self.root / "index" / "reports").glob("*-geo-*.json"))), 1)

    def test_geographic_status_distinguishes_empty_held_and_failed_queries(self):
        def geo(key, *, size, search):
            if search == "Guadeloupe":
                return {"agendas": [], "after": None, "held_identity_rows": 2}
            if search == "Guyane":
                raise ValueError("oa_index_unavailable")
            raise ValueError("private secret must not be persisted")
        result = run_observation(self.root, DAY, "status", execute_live=True,
            key=KEY, index_reader=Mock(return_value=index_doc()),
            campaign_runner=self.campaign, segment_runner=self.segments,
            geography_reader=geo)
        status = self.root / "index" / "geographic-status"
        rows = [json.loads((status / f"term-{i:02d}.json").read_text())
                for i in range(3)]
        self.assertEqual(result["geographic_queries_completed"], 1)
        self.assertEqual(result["geographic_queries_failed"], 2)
        self.assertEqual(result["geographic_new_agendas_unverified"], 0)
        self.assertEqual(rows[0]["status"], "completed")
        self.assertEqual(rows[0]["held_identity_rows"], 2)
        self.assertEqual(rows[0]["new_agendas"], 0)
        self.assertEqual(rows[1]["reason_code"], "oa_index_unavailable")
        self.assertEqual(rows[2]["reason_code"], "ValueError")
        self.assertNotIn("private secret", (status / "term-02.json").read_text())

    def test_existing_geographic_cursor_recovers_missing_priority_evidence_once(self):
        from ptitesondes_national_shadow_observation import (
            geographic_index_sample, GEOGRAPHY_SCHEMA,
        )
        index = self.root / "index"
        index.mkdir(mode=0o700)
        reports = index / "reports"
        reports.mkdir(mode=0o700)
        cursor = index / "geographic-cursor.json"
        _write_atomic_private(cursor, json.dumps({
            "schema": GEOGRAPHY_SCHEMA, "next_term": 6}).encode())
        calls = []
        def geo(key, *, size, search):
            calls.append(search)
            return {"agendas": [], "after": None}
        geographic_index_sample(index, reports, DAY, "recover", KEY, geo)
        self.assertEqual(calls, list(GEOGRAPHIC_TERMS[:3]))
        self.assertEqual(json.loads(cursor.read_text())["next_term"], 6)
        calls.clear()
        geographic_index_sample(index, reports, DAY, "resume", KEY, geo)
        self.assertEqual(calls, list(GEOGRAPHIC_TERMS[6:9]))
        self.assertEqual(json.loads(cursor.read_text())["next_term"], 9)
        self.assertEqual(len(list((index / "geographic-status").glob("*.json"))), 6)

    def test_geographic_dry_run_never_reads_sources(self):
        reader = Mock(side_effect=AssertionError("unexpected network"))
        result = run_observation(self.root, DAY, "geo-dry",
                                 geography_reader=reader)
        self.assertEqual(result["public_writes"], 0)
        reader.assert_not_called()
        self.assertFalse((self.root / "index").exists())

    def test_failed_recent_index_preserves_existing_rotation_and_retries(self):
        self.invoke()
        self.invoke(batch_id="second")
        saved_cursor = (self.root / "index" / "cursor.json").read_bytes()
        before = self.campaign.call_count
        failed = Mock(side_effect=ValueError("invalid_oa_index_cursor"))
        with self.assertRaisesRegex(ValueError, "invalid_oa_index_cursor"):
            self.invoke(batch_id="failed", index=failed)
        self.assertGreater(self.campaign.call_count, before)
        self.assertEqual(controller_read(self.root / "controller.json")["invocations"], 2)
        self.assertEqual((self.root / "index" / "cursor.json").read_bytes(), saved_cursor)
        self.assertFalse((self.root / "index" / "recent-cursor.json").exists())
        diagnostic = json.loads((self.root / "index" /
                                 "last-recent-read-failure.json").read_text())
        self.assertEqual(diagnostic["reason_code"], "invalid_oa_index_cursor")
        self.assertEqual(diagnostic["public_writes"], 0)
        self.assertFalse(diagnostic["publication_ready"])
        retry = Mock(return_value=index_doc(998877))
        result, _ = self.invoke(batch_id="retry", index=retry)
        self.assertEqual(retry.call_args.kwargs["sort"], "recentlyAddedEvents.desc")
        self.assertEqual(result["new_index_census"], 1)

    def test_cursor_subtype_is_archived_without_private_values(self):
        from ptitesondes_national_shadow_observation import write_index_read_failure
        index = self.root / "index"
        index.mkdir(mode=0o700, parents=True, exist_ok=True)
        from datetime import date
        for reason in ("shape", "type", "range", "unchanged", "empty_page"):
            code = "invalid_oa_index_cursor_" + reason
            write_index_read_failure(index, "recent", date(2026, 12, 15),
                                     ValueError(code))
            record = json.loads((index / "last-recent-read-failure.json").read_text())
            self.assertEqual(record["reason_code"], code)
            self.assertEqual(record["public_writes"], 0)
            self.assertFalse(record["publication_ready"])

    def test_failed_recent_sort_does_not_freeze_legacy_census(self):
        self.invoke()
        self.invoke(batch_id="second")
        def reader(configured, **kwargs):
            if kwargs.get("sort") == "recentlyAddedEvents.desc":
                raise ValueError("invalid_oa_index_cursor")
            self.assertEqual(kwargs["start_cursor"], [1, 778899])
            return index_doc(998877)
        calls = Mock(side_effect=reader)
        with self.assertRaisesRegex(ValueError, "invalid_oa_index_cursor"):
            self.invoke(batch_id="fallback", index=calls)
        self.assertEqual(calls.call_count, 2)
        index_dir = self.root / "index"
        self.assertEqual(json.loads((index_dir / "cursor.json").read_text())["after"],
                         [1, 998877])
        self.assertFalse((index_dir / "recent-cursor.json").exists())
        self.assertEqual(len(available_index_reports(index_dir / "reports")), 2)
        self.assertEqual(controller_read(self.root / "controller.json")["invocations"], 2)
        # The failed recent census is still due on the next invocation.
        retry = Mock(return_value=index_doc(998878))
        self.invoke(batch_id="retry", index=retry)
        self.assertEqual(retry.call_args.kwargs["sort"], "recentlyAddedEvents.desc")
        self.assertEqual(json.loads((index_dir / "cursor.json").read_text())["after"],
                         [1, 998877])

    def test_index_diagnostic_never_contains_unknown_error_text(self):
        failed = Mock(side_effect=ValueError("https://private.invalid/?key=SECRET"))
        with self.assertRaises(ValueError):
            self.invoke(index=failed)
        raw = (self.root / "index" / "last-legacy-read-failure.json").read_text()
        self.assertNotIn("SECRET", raw)
        self.assertEqual(json.loads(raw)["reason_code"],
                         "invalid_or_conflicting_source_evidence")

    def test_default_dry_run_no_network_or_private_writes(self):
        report, reader = self.invoke(live=False)
        self.assertEqual(report["mode"], "dry_run_no_network_or_writes")
        self.assertFalse((self.root / "controller.json").exists())
        self.assertFalse((self.root / "index").exists())
        reader.assert_not_called()
        self.campaign.assert_not_called()
        self.segments.assert_not_called()

    def test_first_live_batch_is_read_only_and_resumable(self):
        result, reader = self.invoke()
        self.assertEqual(result["new_index_census"], 1)
        self.assertEqual(result["index_batches_advanced"], 1)
        self.assertEqual(result["segments_examined"], 2)
        self.assertEqual(result["event_slots_examined"], 5)
        self.assertFalse(result["publication_ready"])
        self.assertFalse(result["publisher_connected"])
        self.assertEqual(result["public_writes"], 0)
        self.assertEqual(controller_read(self.root / "controller.json")["invocations"], 1)
        self.assertEqual(len(available_index_reports(self.root / "index" / "reports")), 1)
        reader.assert_called_once()
        self.assertEqual(self.campaign.call_args.args[0]["day"], DAY)
        self.assertEqual(self.segments.call_args.args[2], DAY)

    def test_next_day_retains_previous_batch_without_rescanning(self):
        self.invoke()
        old = list((self.root / "index" / "reports").iterdir())[0]
        original = old.read_bytes()
        result, reader = self.invoke(day=DAY + timedelta(days=1),
                                     batch_id="run2")
        self.assertEqual(result["new_index_census"], 0)
        self.assertEqual(result["stored_index_batches"], 1)
        reader.assert_not_called()
        self.assertEqual(old.read_bytes(), original)
        self.assertEqual(self.segments.call_args.args[2], DAY)

    def test_daily_census_runs_on_third_scheduled_invocation(self):
        # With two scheduled runs daily, the first run and then every
        # second following invocation should collect the unfiltered index.
        self.invoke()
        second, second_reader = self.invoke(batch_id="second")
        self.assertEqual(second["new_index_census"], 0)
        second_reader.assert_not_called()
        third, third_reader = self.invoke(
            day=DAY + timedelta(days=1), batch_id="new-day",
            index=Mock(return_value=index_doc(889900)))
        third_reader.assert_called_once()
        self.assertEqual(third["new_index_census"], 1)
        self.assertEqual(third["stored_index_batches"], 2)
        self.assertEqual(third["public_writes"], 0)
        self.assertFalse(third["publication_ready"])

    def test_recently_active_index_uses_independent_cursor_and_resumes(self):
        self.invoke()
        self.invoke(batch_id="second")
        first_legacy = json.loads((self.root / "index" / "cursor.json")
                                  .read_text())
        self.assertEqual(first_legacy["after"], [1, 778899])
        active = Mock(return_value=index_doc(998877))
        third, _ = self.invoke(day=DAY + timedelta(days=1),
                               batch_id="third", index=active)
        self.assertEqual(third["new_index_census"], 1)
        self.assertEqual(active.call_args.kwargs["sort"],
                         "recentlyAddedEvents.desc")
        self.assertEqual(active.call_args.kwargs["start_cursor"], None)
        recent = json.loads((self.root / "index" / "recent-cursor.json")
                            .read_text())
        self.assertEqual(recent["after"], [1, 998877])
        self.assertEqual(json.loads((self.root / "index" / "cursor.json")
                                    .read_text()), first_legacy)
        names = [p.name for p, _ in available_index_reports(
            self.root / "index" / "reports")]
        self.assertEqual(len(names), 2)
        self.assertTrue(any("-recent.json" in name for name in names))
        self.invoke(day=DAY + timedelta(days=1), batch_id="fourth")
        old = Mock(return_value=index_doc(445566))
        self.invoke(day=DAY + timedelta(days=2), batch_id="fifth",
                    index=old)
        # Both cursors remain independent, even after another observation.
        self.assertTrue((self.root / "index" / "cursor.json").exists())
        self.assertTrue((self.root / "index" / "recent-cursor.json").exists())

    def test_recent_index_interrupted_write_recovery_is_idempotent(self):
        self.invoke()
        self.invoke(batch_id="second")
        with patch("ptitesondes_national_shadow_observation._write_state_atomic",
                   side_effect=OSError("power loss")):
            with self.assertRaises(OSError):
                self.invoke(day=DAY + timedelta(days=1),
                            batch_id="third", index=Mock(
                                return_value=index_doc(20261234)))
        index_dir = self.root / "index"
        self.assertTrue((index_dir /
                         "pending-recent-index-transaction.json").is_file())
        self.assertFalse((index_dir / "recent-cursor.json").exists())
        reader = Mock(return_value=index_doc(111222))
        resumed, _ = self.invoke(day=DAY + timedelta(days=1),
                                 batch_id="recovery", index=reader)
        reader.assert_not_called()
        self.assertFalse((index_dir /
                          "pending-recent-index-transaction.json").exists())
        self.assertEqual(json.loads((index_dir / "recent-cursor.json")
                                    .read_text())["after"], [1, 20261234])
        self.assertEqual(resumed["new_index_census"], 0)

    def test_later_new_report_joins_rotation_without_erasing_old(self):
        self.invoke()
        original = list((self.root / "index" / "reports").iterdir())[0]
        state = {"schema": CONTROLLER_SCHEMA, "invocations": 12,
                 "next_batch_index": 0}
        _write_atomic_private(self.root / "controller.json",
                              (json.dumps(state) + "\n").encode())
        index = Mock(return_value=index_doc(778900))
        result, _ = self.invoke(day=DAY + timedelta(days=1),
                                batch_id="run2", index=index)
        self.assertEqual(result["new_index_census"], 1)
        self.assertEqual(result["stored_index_batches"], 2)
        self.assertEqual(result["index_batches_examined"], 2)
        self.assertTrue(original.is_file())
        self.assertEqual(self.segments.call_args.args[2], DAY + timedelta(days=1))

    def test_invalid_older_report_is_held_not_removed_or_starving_new(self):
        self.invoke()
        invalid = self.root / "index" / "reports" / "index-2026-11-20-bad.json"
        invalid.write_text("{}", encoding="utf-8")
        invalid.chmod(0o600)
        self.campaign.reset_mock()
        out, _ = self.invoke(day=DAY, batch_id="run2")
        self.assertEqual(out["stored_index_batches"], 2)
        self.assertGreaterEqual(out["held_for_research"], 1)
        self.assertTrue(invalid.exists())
        self.assertGreaterEqual(self.campaign.call_count, 1)

    def test_empty_oversized_and_invalid_date_index_reports_do_not_starve_others(self):
        self.invoke()
        report_dir = self.root / "index" / "reports"
        for name, raw in (
            ("index-2026-11-19-empty.json", b""),
            ("index-2026-11-18-too_big.json", b" " * 800001),
            ("index-2026-99-99-bad_date.json", b"{}"),
        ):
            path = report_dir / name
            path.write_bytes(raw)
            path.chmod(0o600)
        self.campaign.reset_mock()
        with patch("ptitesondes_national_shadow_observation.INDEX_EVERY_N_INVOCATIONS", 12):
            first, _ = self.invoke(batch_id="fresh")
            second, _ = self.invoke(batch_id="fresher")
        self.assertEqual(first["stored_index_batches"], 4)
        self.assertGreaterEqual(first["held_for_research"], 1)
        self.assertEqual(second["stored_index_batches"], 4)
        # Two bounded fair rotations, not one unbounded catch-up.
        self.assertEqual(self.campaign.call_count, 1)

    def test_crash_after_report_before_cursor_is_recovered_without_requery(self):
        index = Mock(return_value=index_doc())
        with patch("ptitesondes_national_shadow_observation._write_state_atomic",
                   side_effect=OSError("injected power loss")):
            with self.assertRaises(OSError):
                self.invoke(index=index)
        pending = self.root / "index" / "pending-index-transaction.json"
        self.assertTrue(pending.exists())
        self.assertEqual(len(available_index_reports(
            self.root / "index" / "reports")), 1)
        self.assertFalse((self.root / "index" / "cursor.json").exists())
        resumed, reader = self.invoke(batch_id="after_restart",
                                      index=Mock(return_value=index_doc(99)))
        reader.assert_not_called()
        self.assertEqual(resumed["stored_index_batches"], 1)
        self.assertEqual(resumed["new_index_census"], 0)
        self.assertFalse(pending.exists())
        self.assertEqual(json.loads((self.root / "index" / "cursor.json")
                                    .read_text())["after"], [1, 778899])

    def test_crash_before_report_retries_original_cursor(self):
        index = Mock(return_value=index_doc())
        with patch("ptitesondes_national_shadow_observation._write_new_report",
                   side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):
                self.invoke(index=index)
        pending = self.root / "index" / "pending-index-transaction.json"
        self.assertTrue(pending.exists())
        self.assertEqual(len(available_index_reports(
            self.root / "index" / "reports")), 0)
        retried, reader = self.invoke(batch_id="recovery",
                                      index=Mock(return_value=index_doc()))
        reader.assert_called_once()
        self.assertEqual(retried["new_index_census"], 1)
        self.assertFalse(pending.exists())

    def test_tampered_index_transaction_refuses_cursor_advance(self):
        index = Mock(return_value=index_doc())
        with patch("ptitesondes_national_shadow_observation._write_state_atomic",
                   side_effect=OSError("interruption")):
            with self.assertRaises(OSError):
                self.invoke(index=index)
        stored = next((self.root / "index" / "reports").iterdir())
        stored.write_text('{"altered":true}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError,
                                    "index_transaction_report_digest_mismatch"):
            recover_pending_index(self.root / "index",
                                  self.root / "index" / "reports")
        self.assertFalse((self.root / "index" / "cursor.json").exists())

    def test_metrics_count_distinct_exact_sessions_and_unknown_categories(self):
        campaign = self.root / "test-campaign"
        campaign.mkdir(mode=0o700)
        uid, digest = 19191, "b" * 64
        lead = {
            "agenda_uid": uid, "event_uid": 45678,
            "publication_ready": False, "public_writes": 0,
            "city_unverified": "Village sans rues numérotées",
            "venue_unverified": "Place publique",
            "country_code_unverified": "FR",
            "explicit_source_session_intervals": [
                {"begin": "2026-11-23T09:00:00+01:00",
                 "end": "2026-11-23T10:00:00+01:00"},
                {"begin": "2026-11-23T14:00:00+01:00",
                 "end": "2026-11-23T15:00:00+01:00"},
            ],
        }
        unknown = dict(lead, event_uid=45679,
                       editorial_category_proposal=None)
        unknown["explicit_source_session_intervals"] = []
        good = {
            "schema": "ptitesondes.private_oa_agenda_event_exploration.v1",
            "campaign_meta": {"source_sha256": digest, "scan_day": str(DAY)},
            "event_leads": [lead], "unclassified_editorial_research_only": [unknown],
            "publication_ready": False, "public_writes": 0,
        }
        goodpath = campaign / "agenda-0000-segment-0000.json"
        goodpath.write_text(json.dumps(good), encoding="utf-8")
        goodpath.chmod(0o600)
        # A malformed second report cannot partially inflate the census.
        malformed = dict(good, event_leads=[
            lead, dict(lead, publication_ready=True)])
        badpath = campaign / "agenda-0000-segment-0001.json"
        badpath.write_text(json.dumps(malformed), encoding="utf-8")
        badpath.chmod(0o600)
        events, sessions, venues, codes = set(), set(), set(), set()
        invalid = summarize_private_segment_hints(
            campaign, digest, DAY, events, sessions, venues, codes)
        self.assertEqual(invalid, 1)
        self.assertEqual(len(events), 2)
        self.assertEqual(len(sessions), 2)
        self.assertEqual(len(venues), 1)
        self.assertEqual(codes, {"FR"})

    def test_unknown_agenda_failure_does_not_starve_its_following_sources(self):
        batch = index_doc(uid=880001)
        batch["new_agenda_candidates"] = [
            dict(batch["new_agenda_candidates"][0],
                 agenda_uid=880001 + i, agenda_slug=f"unlisted-{i}")
            for i in range(4)
        ]
        scanned = Mock(return_value=batch)
        visited = []
        def campaign(plan, **kwargs):
            uid = plan["index_doc"]["new_agenda_candidates"][0]["agenda_uid"]
            visited.append(uid)
            if uid == 880001:
                raise OSError("unreachable agenda: must not starve others")
            return campaign_summary()
        self.campaign.side_effect = campaign

        with patch("ptitesondes_national_shadow_observation.MAX_AGENDAS_PER_BATCH", 3):
            first, _ = self.invoke(index=scanned)
        self.assertEqual(visited, [880001, 880002, 880003])
        self.assertEqual(first["agenda_attempts"], 3)
        self.assertEqual(first["agenda_held_for_research"], 1)
        from ptitesondes_national_shadow_observation import AGENDA_DIAGNOSTIC_SCHEMA
        diagnostic = next((self.root / "campaigns").rglob("agenda-0000-diagnostic.json"))
        first_hold = json.loads(diagnostic.read_text(encoding="utf-8"))
        self.assertEqual(first_hold["schema"], AGENDA_DIAGNOSTIC_SCHEMA)
        self.assertEqual(first_hold["last_status"], "held_for_research")
        self.assertEqual(first_hold["reason_code"], "upstream_or_private_io_error")
        self.assertEqual(first_hold["attempts"], 1)
        self.assertFalse(first_hold["publication_ready"])
        self.assertEqual(first["index_agendas_observed_in_batch_sample"], 4)
        self.assertEqual(first["public_writes"], 0)
        scanned.assert_called_once()

        with patch("ptitesondes_national_shadow_observation.MAX_AGENDAS_PER_BATCH", 3):
            second, _ = self.invoke(batch_id="another", index=Mock())
        self.assertEqual(visited[3:], [880004, 880001, 880002])
        self.assertEqual(second["agenda_attempts"], 3)
        self.assertEqual(second["agenda_held_for_research"], 1)
        self.assertEqual(json.loads(diagnostic.read_text())["attempts"], 2)
        # Bad source remains retryable, never removed from the index.
        self.assertEqual(len(available_index_reports(
            self.root / "index" / "reports")), 1)

    def test_private_diagnostic_excludes_external_error_details(self):
        from ptitesondes_national_shadow_observation import _safe_failure_reason
        message = "https://private.invalid/credential?key=SECRET"
        self.assertEqual(_safe_failure_reason(OSError(message)),
                         "upstream_or_private_io_error")
        self.assertEqual(_safe_failure_reason(TimeoutError(message)),
                         "source_timeout")
        self.assertEqual(_safe_failure_reason(ValueError(message)),
                         "invalid_or_conflicting_source_evidence")
        result, _ = self.invoke()
        private = next((self.root / "campaigns").rglob("agenda-0000-diagnostic.json"))
        self.assertNotIn("SECRET", private.read_text())
        self.assertEqual(result["public_writes"], 0)

    def test_national_index_does_not_use_historical_sources_json(self):
        """Known and unknown OA agenda IDs must all enter discovery."""
        existing_historical_id = 84140759
        unknown_id = 88008997
        known = index_doc(existing_historical_id)
        unknown = dict(known["new_agenda_candidates"][0],
                       agenda_uid=unknown_id,
                       agenda_slug="totally-unlisted-unknown")
        known["new_agenda_candidates"].append(unknown)
        reader = Mock(return_value=known)
        out, _ = self.invoke(index=reader)
        reader.assert_called_once()
        self.assertEqual(reader.call_args.args[0], [])
        self.assertEqual(out["index_agendas_observed_in_batch_sample"], 2)
        self.assertEqual(out["agenda_attempts"], 2)

    def test_single_agenda_selector_survives_crash_and_validates_state(self):
        batch = index_doc(uid=990001)
        batch["new_agenda_candidates"] = [
            dict(batch["new_agenda_candidates"][0],
                 agenda_uid=990001 + i, agenda_slug=f"new-{i}")
            for i in range(5)
        ]
        with patch("ptitesondes_national_shadow_observation.MAX_AGENDAS_PER_BATCH", 3):
            self.invoke(index=Mock(return_value=batch))
        selector = next((self.root / "campaigns").rglob("agenda-selector.json"))
        progress = json.loads(selector.read_text())
        self.assertEqual(progress["next_index"], 3)
        with patch("ptitesondes_national_shadow_observation.MAX_AGENDAS_PER_BATCH", 3):
            self.invoke(batch_id="retry", index=Mock())
        progress = json.loads(selector.read_text())
        self.assertEqual(progress["next_index"], 1)
        progress["next_index"] = -1
        selector.write_text(json.dumps(progress), encoding="utf-8")
        with self.assertRaisesRegex(ValueError,
                                    "invalid_private_agenda_selector"):
            from ptitesondes_national_shadow_observation import rotate_agendas_independently
            index_doc_local = batch
            rotate_agendas_independently(
                index_doc_local,
                next((self.root / "campaigns").iterdir()).name + "0" * 40,
                DAY, selector.parent,
                next((self.root / "rotations").iterdir()),
                KEY, self.campaign, self.segments)

    def test_real_160_agenda_backlog_is_drained_in_eight_bounded_passes(self):
        """Discovery of 160 agendas must not cause an ever-growing backlog."""
        batch = index_doc(uid=900001)
        batch["new_agenda_candidates"] = [
            {**batch["new_agenda_candidates"][0],
             "agenda_uid": 900001 + i, "agenda_slug": f"open-world-{i}"}
            for i in range(160)
        ]
        first_index = Mock(return_value=batch)
        with patch("ptitesondes_national_shadow_observation.INDEX_EVERY_N_INVOCATIONS", 12):
            first, _ = self.invoke(index=first_index)
        self.assertEqual(first["agenda_attempts"], 20)
        self.assertEqual(first["index_agendas_observed_in_batch_sample"], 160)
        with patch("ptitesondes_national_shadow_observation.INDEX_EVERY_N_INVOCATIONS", 12):
            for idx in range(1, 8):
                later, reader = self.invoke(
                    batch_id=f"continuation-{idx}", index=Mock())
                self.assertEqual(later["agenda_attempts"], 20)
                reader.assert_not_called()
        self.assertEqual(self.campaign.call_count, 160)
        observed = [
            call.args[0]["index_doc"]["new_agenda_candidates"][0]["agenda_uid"]
            for call in self.campaign.call_args_list
        ]
        self.assertEqual(observed, list(range(900001, 900161)))
        selector = next((self.root / "campaigns").rglob("agenda-selector.json"))
        self.assertEqual(json.loads(selector.read_text())["next_index"], 0)
        self.assertEqual(controller_read(
            self.root / "controller.json")["invocations"], 8)
        self.assertEqual(later["public_writes"], 0)
        first_index.assert_called_once()

    def test_time_budget_preserves_next_agenda_after_partial_rotation(self):
        from ptitesondes_national_shadow_observation import (
            MAX_AGENDAS_PER_BATCH, MAX_AGENDA_ROTATION_SECONDS,
            rotate_agendas_independently,
        )
        self.assertGreaterEqual(MAX_AGENDAS_PER_BATCH, 14)
        self.assertLess(MAX_AGENDA_ROTATION_SECONDS, 1800)
        doc = index_doc(uid=80001)
        doc["new_agenda_candidates"] = [
            {**doc["new_agenda_candidates"][0],
             "agenda_uid": 80001 + i, "agenda_slug": f"unlisted-{i}"}
            for i in range(6)
        ]
        campaign = self.root / "campaign"
        rotations = self.root / "rotation"
        campaign.mkdir(mode=0o700)
        rotations.mkdir(mode=0o700)
        truncated = rotate_agendas_independently(
            doc, "a" * 64, DAY, campaign, rotations, KEY,
            self.campaign, self.segments,
            clock=Mock(side_effect=[100, 100, 100 +
                                    MAX_AGENDA_ROTATION_SECONDS + 1]))
        self.assertEqual(truncated["agenda_attempts"], 2)
        self.assertEqual(json.loads((campaign / "agenda-selector.json")
                                    .read_text())["next_index"], 2)
        resumed = rotate_agendas_independently(
            doc, "a" * 64, DAY, campaign, rotations, KEY,
            self.campaign, self.segments, clock=lambda: 100)
        self.assertEqual(resumed["agenda_attempts"], 6)
        self.assertEqual(self.campaign.call_args_list[2].args[0][
            "index_doc"]["new_agenda_candidates"][0]["agenda_uid"], 80003)

    def test_rejects_invalid_or_unsafe_parameters(self):
        self.assertIsNone(REPORT_RE.fullmatch("index-2026-11-21-segment.json.bak"))
        self.assertIsNone(BATCH_RE.fullmatch("bad/segment"))
        with self.assertRaises(ValueError):
            run_observation(self.root, DAY, "bad/segment")
        with self.assertRaises(ValueError):
            run_observation(self.root, DAY, "good",
                            execute_live=True, key="")

    def test_private_results_have_no_event_id_venue_or_source_url(self):
        out, _ = self.invoke()
        dumped = json.dumps(out, ensure_ascii=False)
        self.assertNotIn("unknown-agenda", dumped)
        self.assertNotIn("778899", dumped)
        self.assertNotIn("https://", dumped)
        self.assertNotIn(KEY, dumped)

    def test_scheduled_national_observation_is_private_main_only_and_pausable(self):
        workflow = (ROOT / ".github/workflows/ptitesondes-national-shadow-observation.yml")
        content = workflow.read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", content)
        self.assertIn("  schedule:", content)
        self.assertIn("- cron: '05 05 * * *'", content)
        self.assertIn("- cron: '05 16 * * *'", content)
        self.assertIn("github.event_name == 'schedule'", content)
        self.assertIn("vars.PTITESONDES_NATIONAL_OBSERVATION != 'paused'", content)
        self.assertIn("github.ref == 'refs/heads/main'", content)
        self.assertIn("github.repository == 'Sarogal/Ondes-Catalogues'", content)
        self.assertIn("if: github.event_name == 'pull_request'", content)
        self.assertIn("ref: main", content)
        self.assertIn("persist-credentials: false", content)
        # Live scheduled observation is deliberately not an admission path,
        # and must never directly mutate the public map.
        self.assertNotIn("deploy-pages", content)
        self.assertNotIn("docs/ptitesondes/sorties.json", content)
        self.assertNotIn("ptitesondes_candidate_promotion.py", content)
        self.assertIn("private_observation_readonly", content)
        self.assertIn("publication_ready", content)
        self.assertIn("public_writes", content)
        self.assertIn("ptitesondes-public-private-intake", content)
        self.assertIn("pending-index-transaction.json pending-recent-index-transaction.json", content)
        self.assertIn('rm -f -- "$DEST/index/$journal"', content)
        self.assertNotIn("--delete", content)

    def test_observer_deployment_and_handoff_only_on_approved_main(self):
        workflow = ROOT / ".github/workflows/ptitesondes-national-shadow-observation.yml"
        content = workflow.read_text(encoding="utf-8")
        self.assertIn("  push:\n    branches: [main]", content)
        self.assertIn("github.event_name == 'push'", content)
        self.assertIn('scripts/ptitesondes_openagenda_public_agenda_index.py', content)
        # No private credentials are carried into the separate dispatch job.
        before, dispatch = content.split("  request-intake:", 1)
        self.assertIn("needs: observe-private", dispatch)
        self.assertIn("needs.observe-private.result == 'success'", dispatch)
        self.assertIn("needs.observe-private.outputs.research == 'true'", dispatch)
        self.assertIn("needs.observe-private.outputs.persisted == 'true'", dispatch)
        self.assertIn("vars.PTITESONDES_PUBLIC_INTAKE != 'paused'", dispatch)
        self.assertIn("vars.PTITESONDES_NATIONAL_OBSERVATION != 'paused'", dispatch)
        self.assertIn("github.ref == 'refs/heads/main'", dispatch)
        self.assertIn("github.repository == 'Sarogal/Ondes-Catalogues'", dispatch)
        self.assertIn("actions: write", dispatch)
        self.assertNotIn("actions: write", before)
        self.assertNotIn("secrets.", dispatch)
        self.assertNotIn("gh run watch", dispatch)
        self.assertIn("gh workflow run ptitesondes-private-intake-on-public-runners.yml", dispatch)
        self.assertIn("-f cycle=outings -f mode=write -f recovery=none", dispatch)
        self.assertIn('r["event_slots_examined"] > 0', before)
        self.assertGreater(before.index('echo "persisted=true"'), before.index('push origin HEAD:automation/ptitesondes-intake'))


if __name__ == "__main__":
    unittest.main()
