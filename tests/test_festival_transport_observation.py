"""Offline-only checks for regional festival transport telemetry."""
from datetime import datetime, timedelta
from email.message import Message
from io import BytesIO
from pathlib import Path
import sys
from unittest import TestCase, mock
from urllib.request import HTTPSHandler, build_opener
from urllib.response import addinfourl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "festival-automation"))

import dns_pinned_https
import official_watch
import regional_festival_discovery as regional
from regional_source_diagnostics import KEY, record_regional_diagnostics
from source_transport_observation import new_cost, observe
from automation.common import adaptive_source_shadow as shadow

BASE = "https://sortir.limoges.fr/agenda"
REGION = "Nouvelle-Aquitaine"
SEED = {"id": "na-limoges", "region": REGION, "url": BASE}
DAY = "2026-12-30"
# Freeze the fixture civil day independently of the CI runner clock.
WHEN = DAY + "T12:00:00+00:00"


def report():
    return {"schema": "grossesondes.source-watch-report.v1", "date": DAY}


class FakeHTTPS(HTTPSHandler):
    def __init__(self, urls, blocked=False):
        super().__init__()
        self.urls, self.blocked = urls, blocked

    def https_open(self, request):
        url = request.full_url
        self.urls.append(url)
        headers = Message()
        headers["Content-Type"] = "text/html; charset=utf-8"
        code = 200
        if url == BASE:
            code = 302
            headers["Location"] = ("https://another.example/unsafe" if self.blocked
                                   else BASE + "/canonical")
        response = addinfourl(BytesIO(b"<html></html>"), headers, url, code)
        response.msg = "fixture"
        return response


class FestivalTransportTests(TestCase):
    def setUp(self):
        # The suite can run across midnight in Paris, including in the full
        # synchronizer campaigns. Keep the fixture clock and report day aligned.
        patch = mock.patch.object(regional, "datetime", wraps=datetime)
        self.clock = patch.start()
        self.addCleanup(patch.stop)
        self.clock.now.return_value = datetime.fromisoformat(WHEN)

    def test_midnight_rollover_still_omits_mismatched_measurement(self):
        urls, state = [], {"schema": "grossesondes.source-watch.v1"}
        # Simulate the documented production guard: a report for yesterday
        # must not attach the transport cost of a read starting today.
        self.clock.now.return_value = datetime.fromisoformat(WHEN) + timedelta(days=1)
        def factory(*handlers):
            return build_opener(*handlers, FakeHTTPS(urls))
        with mock.patch.object(official_watch, "build_opener", factory):
            regional.scan_regional_indexes(report(), state, [SEED], DAY)
        self.assertEqual(urls, [BASE, BASE + "/canonical"])
        row = state[KEY][BASE]
        self.assertEqual(row["status"], "SCANNED")
        self.assertNotIn("transportObservation", row)
        self.assertNotIn("transportMethod", row)
        self.assertFalse(row["publication_authorized"])

    def test_regional_redirects_and_no_extra_reads(self):
        for blocked in (False, True):
            with self.subTest(blocked=blocked):
                urls, state = [], {"schema": "grossesondes.source-watch.v1"}
                def factory(*handlers):
                    return build_opener(*handlers, FakeHTTPS(urls, blocked))
                with mock.patch.object(official_watch, "build_opener", factory):
                    regional.scan_regional_indexes(report(), state, [SEED], DAY)
                row = state[KEY][BASE]
                cost = row["transportObservation"]["kinds"]["root"]
                self.assertEqual(row["transportMethod"], "urllib")
                self.assertEqual(cost["logicalCalls"], 1)
                self.assertEqual(cost["dispatches"], 1 if blocked else 2)
                self.assertEqual(cost["failedCalls"], int(blocked))
                self.assertEqual(urls, [BASE] if blocked else [BASE, BASE + "/canonical"])
                self.assertEqual(row["status"], "INACCESSIBLE" if blocked else "SCANNED")
                self.assertFalse(row["publication_authorized"])

    def test_pinned_reader_preserves_redirect_guard(self):
        for blocked in (False, True):
            with self.subTest(blocked=blocked):
                urls, cost = [], new_cost()
                def opener(url):
                    urls.append(url)
                    if len(urls) == 1:
                        return 302, {"location": ("https://another.example/unsafe" if blocked
                                                   else BASE + "/canonical")}, b""
                    return 200, {"content-type": "text/html"}, b"<html></html>"
                with observe(cost, "root"):
                    if blocked:
                        with self.assertRaises(ValueError):
                            dns_pinned_https.fetch_public_html(BASE, opener=opener)
                    else:
                        self.assertEqual(dns_pinned_https.fetch_public_html(BASE, opener=opener),
                                         "<html></html>")
                self.assertEqual(urls, [BASE] if blocked else [BASE, BASE + "/canonical"])
                self.assertEqual(cost["kinds"]["root"]["dispatches"], 1 if blocked else 2)
                self.assertEqual(cost["kinds"]["root"]["failedCalls"], int(blocked))

    def test_shared_lane_records_pinned_transport(self):
        state = {"schema": "grossesondes.source-watch.v1"}
        with mock.patch.object(regional, "SHARED_INDEX_URLS", frozenset([BASE])), \
             mock.patch.object(dns_pinned_https, "_one_request",
                               return_value=(200, {"content-type": "text/html"}, b"<html></html>")) as read:
            regional.scan_regional_indexes(report(), state, [SEED], DAY)
        read.assert_called_once_with(BASE)
        row = state[KEY][BASE]
        self.assertEqual(row["transportMethod"], "dns_pinned")
        self.assertEqual(row["transportObservation"]["kinds"]["root"]["dispatches"], 1)

    def test_injected_reader_unmeasured_and_no_candidate_authority(self):
        state = {"schema": "grossesondes.source-watch.v1"}
        reader = mock.Mock(return_value="<html></html>")
        regional.scan_regional_indexes(report(), state, [SEED], DAY, fetch=reader)
        reader.assert_called_once_with(BASE)
        row = state[KEY][BASE]
        self.assertNotIn("transportObservation", row)
        self.assertFalse(row["publication_authorized"])

    def test_diagnostics_preserve_only_valid_measurements(self):
        cost = new_cost()
        cost["kinds"]["root"].update(logicalCalls=1, dispatches=2, elapsedMs=50)
        item = {"index_url": BASE, "checked_url": BASE, "region": REGION,
                "status": "SCANNED", "thematic_links": 4,
                "transportObservation": cost, "transportObservedAt": WHEN,
                "transportMethod": "urllib"}
        state = {"schema": "grossesondes.source-watch.v1"}
        record_regional_diagnostics(state, [item], regional.APPROVED, DAY, official_watch.permitted_url)
        record_regional_diagnostics(state, [], regional.APPROVED, DAY, official_watch.permitted_url)
        row = state[KEY][BASE]
        self.assertEqual(row["transportObservation"], cost)
        registry = {"schema": regional.SCHEMA, "indexes": [SEED]}
        pool, rows, skipped = shadow.festival_inputs(state, registry)
        self.assertEqual(skipped, 0)
        self.assertEqual(rows[0]["requests"], 2)
        self.assertEqual(rows[0]["elapsed_ms"], 50)
        self.assertEqual(rows[0]["raw_leads"], 4)
        self.assertIsNone(rows[0]["verified_new"])
        self.assertIsNone(rows[0]["confirmed_publications"])
        day = datetime.fromisoformat(DAY).date()
        first = shadow.merge(None, rows, day)
        self.assertEqual(shadow.merge(first, rows, day), first)
        self.assertEqual(shadow.ranking(first, pool, 1, day)["measuredSources"], 0)
        row["transportObservation"]["kinds"]["root"]["dispatches"] = True
        record_regional_diagnostics(state, [], regional.APPROVED, DAY, official_watch.permitted_url)
        self.assertNotIn("transportObservation", state[KEY][BASE])

    def test_page_measurements_are_separate_and_not_root_scores(self):
        root = BASE + "?keys=rock"
        page = root + "&page=1"
        cost = new_cost()
        cost["kinds"]["auxiliary"].update(logicalCalls=1, dispatches=1, elapsedMs=10)
        state = {"schema": "grossesondes.source-watch.v1"}
        outcome = {"index_url": root, "checked_url": page, "region": REGION,
                   "status": "SCANNED", "transportObservation": cost,
                   "transportObservedAt": WHEN, "transportMethod": "urllib"}
        record_regional_diagnostics(state, [outcome], regional.APPROVED, DAY, official_watch.permitted_url)
        self.assertEqual(state[KEY][page]["transportObservation"], cost)
        registry = {"schema": regional.SCHEMA,
                    "indexes": [{"id": "na-limoges-rock", "region": REGION, "url": root}]}
        _, rows, skipped = shadow.festival_inputs(state, registry)
        self.assertEqual(rows, [])
        self.assertEqual(skipped, 1)
