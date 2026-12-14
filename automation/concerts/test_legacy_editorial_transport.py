"""The competitor is never requested by the legacy transport."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import discover


class LegacyEditorialTransportTests(unittest.TestCase):
    def test_exclusion_precedes_robots_cache_or_network(self):
        for host in ("sueurdemetal.com", "www.sueurdemetal.com",
                     "agenda.sueurdemetal.com"):
            url = "https://" + host + "/agenda/"
            with patch.object(discover.urllib.request, "build_opener") as opener:
                self.assertFalse(discover.robots_allow(url, {"https://" + host: True}))
                with self.assertRaisesRegex(ValueError, "editorial collection"):
                    discover.download(url)
                opener.assert_not_called()

    def test_redirect_is_blocked_before_following(self):
        handler = discover.EditorialRedirectHandler()
        request = Request("https://rockfest.fr/")
        with self.assertRaisesRegex(ValueError, "editorial collection"):
            handler.redirect_request(request, None, 302, "Found", {},
                                     "https://www.sueurdemetal.com/agenda/")
        allowed = handler.redirect_request(request, None, 302, "Found", {},
                                           "https://rockfest.fr/programme")
        self.assertEqual(allowed.full_url, "https://rockfest.fr/programme")

    def test_authorized_legacy_robots_semantics_unchanged(self):
        url = "https://rockfest.fr/programme"
        cache = {}
        with patch.object(discover, "download",
                          return_value=("User-agent: *\nDisallow: /private",
                                        "https://rockfest.fr/robots.txt")) as fetch:
            self.assertTrue(discover.robots_allow(url, cache))
            self.assertFalse(discover.robots_allow("https://rockfest.fr/private", cache))
            fetch.assert_called_once_with("https://rockfest.fr/robots.txt",
                                          timeout=7, cap=150_000)


class ShortCadencePilotTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.waits = []
        self.root = "https://rockfest.fr"
        def sleep(seconds):
            self.waits.append(seconds)
            self.now += seconds
        self.pilot = discover.ShortCadencePilot(
            self.root, clock=lambda: self.now, sleeper=sleep)

    def test_short_policy_preserves_all_reads_beyond_ten_seconds(self):
        cache = discover.RobotsObservationCache(cadence=self.pilot)
        with patch.object(discover, "download", return_value=(
                "User-agent: *\nCrawl-delay: 3\n", self.root + "/robots.txt")) as fetch:
            self.assertTrue(discover.robots_allow(self.root + "/agenda", cache))
            self.assertTrue(discover.robots_allow(self.root + "/concert", cache))
            fetch.assert_called_once()
        for index in range(6):
            handler = discover._CadenceRequestHandler(self.pilot)
            handler.https_request(Request(self.root + "/event/" + str(index)))
            handler.finish()
        self.assertEqual(self.waits, [3] * 6)
        self.assertEqual(self.pilot.summary()["waitedSeconds"], 18)
        self.assertEqual(self.pilot.summary()["waitedRequests"], 6)

    def test_redirect_hop_and_other_origins(self):
        self.pilot.policy_read(self.root)
        self.pilot.observe(self.root + "/agenda",
                           {"allowed": True, "minimum_interval_seconds": 2}, True)
        handler = discover._CadenceRequestHandler(self.pilot)
        handler.https_request(Request(self.root + "/agenda"))
        self.now += 1
        handler.https_request(Request(self.root + "/programme"))
        handler.https_request(Request("https://other.fr/agenda"))
        handler.finish()
        self.assertEqual(self.waits, [2, 2])

    def test_long_delay_remains_unactivated_and_permission_is_unchanged(self):
        cache = discover.RobotsObservationCache(cadence=self.pilot)
        with patch.object(discover, "download", return_value=(
                "User-agent: *\nCrawl-delay: 30\nDisallow: /private\n",
                self.root + "/robots.txt")):
            self.assertTrue(discover.robots_allow(self.root + "/agenda", cache))
            self.assertFalse(discover.robots_allow(self.root + "/private", cache))
        self.pilot.before(self.root + "/agenda")
        self.assertEqual(self.waits, [])
        self.assertEqual(self.pilot.summary()["intervalSeconds"], 0)

    def test_incomplete_wait_stops_before_transport(self):
        pilot = discover.ShortCadencePilot(
            self.root, clock=lambda: 100, sleeper=lambda seconds: None)
        pilot.policy_read(self.root)
        pilot.observe(self.root, {"allowed": True, "minimum_interval_seconds": 3}, True)
        handler = discover._CadenceRequestHandler(pilot)
        with self.assertRaises(discover.CadenceWaitIncomplete):
            handler.https_request(Request(self.root + "/agenda"))
        self.assertIsNone(handler.previous_url)


class ShortCadenceGroupTests(unittest.TestCase):
    def test_two_origins_have_independent_completion_clocks(self):
        now = [100.0]
        waits = []
        def sleep(seconds):
            waits.append(seconds)
            now[0] += seconds
        first, second = "https://one.fr", "https://two.fr"
        group = discover.ShortCadenceGroup(
            [first, second], clock=lambda: now[0], sleeper=sleep)
        for root, interval in ((first, 1), (second, 3)):
            group.policy_read(root)
            group.observe(root + "/agenda", {
                "allowed": True, "minimum_interval_seconds": interval}, True)
        group.before(first)
        group.completed(first)
        group.before(second)
        group.completed(second)
        group.before(first)
        group.completed(first)
        group.before("https://other.fr")
        group.completed("https://other.fr")
        group.before(second)
        group.completed(second)
        self.assertEqual(waits, [1, 2, 3])
        report = group.summary()
        self.assertEqual(report["mode"], "short_cadence_group")
        self.assertEqual([x["intervalSeconds"] for x in report["origins"]], [1, 3])
        self.assertEqual([x["waitedSeconds"] for x in report["origins"]], [1, 5])

    def test_group_rejects_duplicate_and_excess_origins(self):
        for roots in ([], ["https://one.fr", "https://one.fr/"],
                      ["https://one.fr", "https://two.fr", "https://three.fr"]):
            with self.assertRaises(ValueError):
                discover.ShortCadenceGroup(roots)

    def test_single_group_keeps_existing_report_schema(self):
        group = discover.ShortCadenceGroup(["https://one.fr"])
        row = group.summary()
        self.assertEqual(row["mode"], "short_cadence_pilot")
        self.assertEqual(row["intervalSeconds"], 0)
        self.assertIn("originDigest", row)


class ShortCadenceSelectionTests(unittest.TestCase):
    def setUp(self):
        import datetime as dt
        import hashlib
        self.now = dt.datetime(2026, 12, 14, 12, tzinfo=dt.timezone.utc)
        self.roots = ["https://one.fr", "https://two.fr", "https://three.fr"]
        self.digests = [hashlib.sha256(root.encode()).hexdigest() for root in self.roots]
        self.sources = {"venues": [
            {"url": root + "/agenda", "priority": priority}
            for root, priority in zip(self.roots, ("P1", "P1", "P2"))]}
        self.metrics = {
            "schema": "grossesondes.concert.intake.metrics.v1",
            "generatedAt": self.now.isoformat(),
            "robotsPolicyObservation": {
                "status": "observed", "cadenceDurationStatus": "observed",
                "cadenceSecondsByOriginDigest": dict(zip(self.digests, (3, 2, 1))),
                "differencesByOriginDigest": {
                    key: {"legacyAllowedCommonDeferred": checks}
                    for key, checks in zip(self.digests, (5, 6, 1))}}}

    def test_select_lowest_estimated_wait_among_measured_priority_origins(self):
        self.assertEqual(discover.select_short_cadence_origin(
            self.metrics, self.sources, self.now), self.roots[1])

    def test_two_measured_origins_preserve_cost_order_and_deduplicate(self):
        self.sources["venues"].append(dict(self.sources["venues"][1]))
        self.assertEqual(discover.select_short_cadence_origins(
            self.metrics, self.sources, self.now, limit=2),
            [self.roots[1], self.roots[0]])
        with self.assertRaises(ValueError):
            discover.select_short_cadence_origins(
                self.metrics, self.sources, self.now, limit=3)

    def test_stale_unmeasured_or_mixed_diagnostics_do_not_activate(self):
        import datetime as dt
        self.assertIsNone(discover.select_short_cadence_origin(
            self.metrics, self.sources, self.now + dt.timedelta(days=2)))
        self.assertIsNone(discover.select_short_cadence_origin(
            self.metrics, self.sources, self.now - dt.timedelta(seconds=1)))
        obs = self.metrics["robotsPolicyObservation"]
        obs["cadenceSecondsByOriginDigest"][self.digests[0]] = 4
        obs["differencesByOriginDigest"][self.digests[1]]["observationErrors"] = 1
        self.assertIsNone(discover.select_short_cadence_origin(
            self.metrics, self.sources, self.now))
        obs.pop("cadenceDurationStatus")
        self.assertIsNone(discover.select_short_cadence_origin(
            self.metrics, self.sources, self.now))

    def test_no_arbitrary_origin_from_private_metrics(self):
        self.assertIsNone(discover.select_short_cadence_origin(
            self.metrics, {"venues": [{"priority": "P1", "url": "https://unknown.fr/"}]},
            self.now))
        self.assertIsNone(discover.select_short_cadence_origin(
            {"robotsPolicyObservation": {}}, self.sources, self.now))


class LegacyRobotsObservationTests(unittest.TestCase):
    def test_comparison_reuses_one_fetch_and_keeps_legacy_decisions(self):
        cache = discover.RobotsObservationCache()
        root = "https://rockfest.fr"
        body = "User-agent: *\nDisallow: /private\nAllow: /private/public\n"
        with patch.object(discover, "download", return_value=(body, root + "/robots.txt")) as fetch:
            self.assertTrue(discover.robots_allow(root + "/agenda", cache))
            self.assertFalse(discover.robots_allow(root + "/private", cache))
            # Legacy first-match denies this; common longest-match allows it.
            self.assertFalse(discover.robots_allow(root + "/private/public", cache))
            fetch.assert_called_once()
        stats = cache.summary()
        self.assertEqual(stats["checks"], 3)
        self.assertEqual(stats["sameDecision"], 2)
        self.assertEqual(stats["legacyHeldCommonAllowed"], 1)
        self.assertEqual(stats["additionalNetworkRequests"], 0)
        import hashlib
        digest = hashlib.sha256(root.encode("utf-8")).hexdigest()
        self.assertEqual(stats["differencesByOriginDigest"],
                         {digest: {"legacyHeldCommonAllowed": 1}})
        self.assertEqual(stats["differenceChecksBeyondCap"], 0)

    def test_cadence_is_observed_not_enforced(self):
        cache = discover.RobotsObservationCache()
        root = "https://rockfest.fr"
        with patch.object(discover, "download", return_value=(
                "User-agent: *\nCrawl-delay: 30\n", root + "/robots.txt")) as fetch:
            self.assertTrue(discover.robots_allow(root + "/agenda", cache))
            self.assertTrue(discover.robots_allow(root + "/concert", cache))
            fetch.assert_called_once()
        self.assertEqual(cache.summary()["legacyAllowedCommonDeferred"], 2)

    def test_cadence_duration_bands_and_origin_values_without_extra_fetch(self):
        import hashlib
        cache = discover.RobotsObservationCache()
        intervals = (1, 3, 4, 10, 11, 60, 61, 86400)
        expected = {}
        for interval in intervals:
            root = "https://festival-" + str(interval) + ".fr"
            body = "User-agent: *\nCrawl-delay: " + str(interval) + "\n"
            with patch.object(discover, "download", return_value=(
                    body, root + "/robots.txt")) as fetch:
                self.assertTrue(discover.robots_allow(root + "/agenda", cache))
                self.assertTrue(discover.robots_allow(root + "/concert", cache))
                fetch.assert_called_once()
            expected[hashlib.sha256(root.encode("utf-8")).hexdigest()] = interval
        report = cache.summary()
        self.assertEqual(report["cadenceChecksByIntervalBand"],
                         {"1-3": 4, "4-10": 4, "11-60": 4, "61-86400": 4})
        self.assertEqual(report["cadenceSecondsByOriginDigest"], expected)
        self.assertEqual(report["legacyAllowedCommonDeferred"], 16)
        self.assertEqual(report["additionalNetworkRequests"], 0)

    def test_invalid_document_and_redirect_are_different_diagnostics(self):
        root = "https://rockfest.fr"
        cache = discover.RobotsObservationCache()
        with patch.object(discover, "download", return_value=(
                "<html>not robots</html>", root + "/robots.txt")):
            self.assertTrue(discover.robots_allow(root + "/agenda", cache))
        self.assertEqual(cache.summary()["legacyAllowedCommonHeld"], 1)
        cache = discover.RobotsObservationCache()
        with patch.object(discover, "download", return_value=(
                "User-agent: *\nDisallow: /private", root + "/other.txt")):
            self.assertTrue(discover.robots_allow(root + "/agenda", cache))
        self.assertEqual(cache.summary()["observationErrors"], 1)
        self.assertEqual(cache.summary()["legacyAllowedCommonHeld"], 0)

    def test_http_status_and_unavailable_remain_legacy_compatible(self):
        from urllib.error import HTTPError
        root = "https://rockfest.fr"
        for code, allowed in ((404, True), (403, False), (429, False), (503, False)):
            with self.subTest(code=code):
                cache = discover.RobotsObservationCache()
                error = HTTPError(root + "/robots.txt", code, "test", {}, None)
                with patch.object(discover, "download", side_effect=error):
                    self.assertEqual(discover.robots_allow(root + "/agenda", cache), allowed)
                self.assertEqual(cache.summary()["sameDecision"], 1)
        cache = discover.RobotsObservationCache()
        with patch.object(discover, "download", side_effect=OSError("test")):
            self.assertFalse(discover.robots_allow(root + "/agenda", cache))
        self.assertEqual(cache.summary()["sameDecision"], 1)

    def test_observation_failure_cannot_change_legacy_result(self):
        root = "https://rockfest.fr"
        cache = discover.RobotsObservationCache()
        with patch.object(discover, "download", return_value=(
                "User-agent: *\nAllow: /", root + "/robots.txt")), \
             patch.object(discover, "parse_policy", side_effect=ValueError("test")):
            self.assertTrue(discover.robots_allow(root + "/agenda", cache))
        self.assertEqual(cache.summary()["observationErrors"], 1)
        self.assertNotIn(root, str(cache.summary()))


if __name__ == "__main__":
    unittest.main()
