import datetime as dt
import io
import sys
from pathlib import Path
from email.message import Message
from urllib.request import HTTPSHandler, build_opener
from urllib.response import addinfourl
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "automation" / "concerts"))
from automation.concerts import discover, intake_metrics
from automation.common import adaptive_source_shadow


class FakeHTTPS(HTTPSHandler):
    """Real urllib redirect/response processing, no actual connection."""
    def __init__(self, urls):
        super().__init__()
        self.urls = urls

    def https_open(self, request):
        url = request.full_url
        self.urls.append(url)
        headers = Message()
        headers["Content-Type"] = "text/html; charset=utf-8"
        code = 200
        content = b"<html></html>"
        if url.endswith("/robots.txt"):
            content = b"User-agent: *\nDisallow: /blocked\n"
        elif url.endswith("/redirect"):
            headers["Location"] = "https://example.org/final"
            code = 302
        elif url.endswith("/failure"):
            code = 503
        response = addinfourl(io.BytesIO(content), headers, url, code)
        response.msg = "fixture"
        return response


def fake_opener(urls):
    return lambda *handlers: build_opener(*handlers, FakeHTTPS(urls))


class TransportTests(TestCase):
    def test_redirect_failure_and_no_added_reads(self):
        cost = discover.new_cost()
        urls = []
        with mock.patch.object(discover.urllib.request, "build_opener", fake_opener(urls)):
            with discover.observe(cost, "root"):
                self.assertEqual(discover.download("https://example.org/redirect")[1],
                                 "https://example.org/final")
            with discover.observe(cost, "auxiliary"):
                with self.assertRaises(discover.urllib.error.HTTPError):
                    discover.download("https://example.org/failure")
            self.assertEqual(discover.download("https://example.org/final")[1],
                             "https://example.org/final")
        self.assertEqual(urls, ["https://example.org/redirect", "https://example.org/final",
                                "https://example.org/failure", "https://example.org/final"])
        self.assertEqual(cost["kinds"]["root"]["dispatches"], 2)
        self.assertEqual(cost["kinds"]["root"]["logicalCalls"], 1)
        self.assertEqual(cost["kinds"]["auxiliary"]["failedCalls"], 1)
        self.assertEqual(cost["kinds"]["auxiliary"]["dispatches"], 1)

    def test_scan_venue_cost_per_source_shared_robots_and_held(self):
        sources = {"venues": [
            {"id": "a", "name": "First Fixture", "url": "https://example.org/agenda", "priority": "P1"},
            {"id": "b", "name": "Second Fixture", "url": "https://example.org/blocked", "priority": "P1"},
        ]}
        urls, report = [], []
        with mock.patch.object(discover.urllib.request, "build_opener", fake_opener(urls)):
            discover.scan_venues(sources, {}, dt.date(2026, 12, 30), report)
        self.assertEqual(urls, ["https://example.org/robots.txt", "https://example.org/agenda"])
        self.assertEqual([x["sourceId"] for x in report], ["a", "b"])
        first, second = [intake_metrics.describe_venue(x) for x in report]
        self.assertEqual(first["transportObservation"]["kinds"]["robots"]["dispatches"], 1)
        self.assertEqual(first["transportObservation"]["kinds"]["root"]["dispatches"], 1)
        self.assertEqual(second["status"], "robots_denied_or_unavailable")
        self.assertEqual(second["transportObservation"]["kinds"]["robots"]["dispatches"], 0)
        self.assertEqual(second["transportObservation"]["kinds"]["root"]["dispatches"], 0)

    def test_metrics_and_shadow_replay_use_stable_id_and_attempt_time(self):
        cost = discover.new_cost()
        cost["kinds"]["root"].update(logicalCalls=1, dispatches=2, elapsedMs=50)
        item = intake_metrics.describe_venue({"sourceId": "a", "venue": "same",
                                               "transportObservation": cost, "pagesChecked": 1})
        registry = {"schema": "grossesondes.concert.sourcelist.v1", "venues": [
            {"id": "a", "name": "same", "priority": "P2"},
            {"id": "b", "name": "same", "priority": "P2"}]}
        report = {"schema": "grossesondes.concert.intake.metrics.v1",
                  "generatedAt": "2026-12-30T12:01:00Z",
                  "venueObservationAt": "2026-12-30T12:00:00Z", "venueSources": [item]}
        pool, rows, skipped = adaptive_source_shadow.concert_inputs(report, registry)
        self.assertEqual(skipped, 0)
        self.assertEqual(rows[0]["source"], "concert:a")
        self.assertEqual(rows[0]["requests"], 2)
        self.assertEqual(rows[0]["elapsed_ms"], 50)
        self.assertIsNone(rows[0]["verified_new"])
        self.assertIsNone(rows[0]["confirmed_publications"])
        day = dt.date(2026, 12, 30)
        initial = adaptive_source_shadow.merge(None, rows, day)
        report["generatedAt"] = "2026-12-30T12:02:00Z"
        again = adaptive_source_shadow.concert_inputs(report, registry)[1]
        self.assertEqual(initial, adaptive_source_shadow.merge(initial, again, day))
        self.assertEqual(adaptive_source_shadow.ranking(initial, pool, 2, day)["measuredSources"], 0)
        # A stale/mismatched identifier and malformed counter cannot create authority.
        item["sourceId"] = "unknown"
        self.assertEqual(adaptive_source_shadow.concert_inputs(report, registry)[2], 1)
        cost["kinds"]["root"]["dispatches"] = True
        bad = intake_metrics.describe_venue({"sourceId": "a", "venue": "same",
                                             "transportObservation": cost})
        self.assertNotIn("transportObservation", bad)
