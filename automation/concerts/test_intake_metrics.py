"""Offline private metrics regression tests: sources and publication counts."""
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import intake_metrics as m


class PrivateMetricsTests(unittest.TestCase):
    def test_sources_and_private_counts_are_separated(self):
        discovery = {"schema": "grossesondes.concert.discovery.v1",
                     "catalogue": {"events": 353},
                     "venueChecks": [
                         {"venue": "A", "adapterDiagnostic": {
                             "detailPagesRead": 3, "detailErrors": 1},
                          "pagesChecked": 4, "eventDetailLinksFound": 54,
                          "eventDetailPagesFetched": 3,
                          "htmlVisibleBillLeads": 2,
                          "candidatesDetected": 2},
                         {"venue": "B", "error": "robots.txt indisponible"},
                         {"venue": "C", "error": "timeout"},
                     ], "partnerChecks": [],
                     "candidates": [{"candidateId": "x"}]}
        tours = {"schema": "grossesondes.concert.discovery.v1",
                 "sourceChecks": [{"artistId": "band",
                                   "status": "fetched",
                                   "candidateCount": 2}],
                 "candidates": [{}, {}]}
        registry = {"schema": "grossesondes.concert.intake.v1", "items": {
            "a": {"status": "pending_review", "stableObservations": 2},
            "b": {"status": "pending_review", "stableObservations": 1},
            "c": {"status": "rejected", "stableObservations": 9},
        }}
        official = {"results": [{"status": "held"}], "evaluated": 1,
                    "held": [{"status": "held"}], "expiredSkipped": 2,
                    "newApprovals": ["proposed"]}
        watch = {"checked": 24, "needsReview": [{"id": "past"}]}
        report = m.build(discovery, tours, registry, official, watch,
                         [{"added": 1, "seenAgain": 2},
                          {"added": 2, "seenAgain": 1}], "2026-11-09")
        self.assertEqual(report["venueSourcesFetched"], 1)
        self.assertEqual(report["venueSourcesRobotsDeniedOrUnavailable"], 1)
        self.assertEqual(report["venueSourcesOtherErrors"], 1)
        self.assertEqual(report["venueSources"][0]["pagesChecked"], 4)
        self.assertEqual(report["venueSources"][0]["eventDetailLinksFound"], 54)
        self.assertEqual(report["venueSources"][0]["eventDetailPagesFetched"], 3)
        self.assertEqual(report["venueSources"][0]["htmlVisibleBillLeads"], 2)
        self.assertEqual(report["venueHtmlVisibleBillLeads"], 2)
        self.assertEqual(report["venueEventDetailPagesFetched"], 3)
        self.assertEqual(report["venueEventLinksDiscovered"], 54)
        self.assertEqual(report["tourSources"][0]["candidateCount"], 2)
        self.assertEqual(report["newPrivateCandidates"], 3)
        self.assertEqual(report["privatePending"], 2)
        self.assertEqual(report["privateEligibleStable"], 1)
        self.assertEqual(report["privateDecided"], 1)
        self.assertEqual(report["approvalsProposed"], 1)
        self.assertEqual(report["publishedWatchAnomalies"], 1)
        self.assertEqual(report["actuallyPublishedByThisIntake"], 0)
        self.assertNotIn("https://", str(report))

    def test_organizer_counts_are_private_and_all_three_archives_count(self):
        discovery = {"schema": "grossesondes.concert.discovery.v1",
                     "catalogue": {"events": 378},
                     "venueChecks": [], "partnerChecks": [], "candidates": []}
        tours = {"schema": "grossesondes.concert.discovery.v1",
                 "sourceChecks": [], "candidates": []}
        organizers = {"schema": "grossesondes.concert.discovery.v1",
                      "candidates": [{"candidateId": "secret-new-band"}],
                      "sourceChecks": [
                          {"organizerSourceId": "reviewed-source",
                           "status": "read", "listingPageFetched": True,
                           "eventDetailLinks": 12,
                           "individualPagesRead": 6,
                           "individualPagesHeld": 2, "candidateCount": 1,
                           "url": "https://secret.example/agenda/"},
                          {"organizerSourceId": "failed-source",
                           "status": "held_source_unavailable",
                           "individualPagesRead": True,
                           "candidateCount": -3}]}
        registry = {"schema": "grossesondes.concert.intake.v1", "items": {}}
        official = {"results": [], "held": [], "newApprovals": []}
        watch = {"needsReview": []}
        report = m.build(discovery, tours, registry, official, watch,
                         [{"added": 1}, {"added": 2}, {"added": 1}],
                         "2026-11-20", organizers=organizers)
        self.assertEqual(report["organizerDiscoveriesThisRun"], 1)
        self.assertEqual(report["organizerSourcesFetched"], 1)
        self.assertEqual(report["organizerSourcesHeld"], 1)
        self.assertEqual(report["organizerDetailPagesRead"], 6)
        self.assertEqual(report["organizerDetailPagesHeld"], 2)
        self.assertEqual(report["newPrivateCandidates"], 4)
        self.assertEqual(report["organizerSources"][1]["individualPagesRead"], 0)
        self.assertNotIn("https://", str(report))
        self.assertNotIn("secret-new-band", str(report))
        with self.assertRaises(ValueError):
            m.build(discovery, tours, registry, official, watch, [],
                    "2026-11-20", organizers={"schema": "invalid"})

    def test_invalid_or_untrusted_counts_cannot_escape_into_metrics(self):
        a = m.describe_venue({
            "venue": "La Rayonne",
            "pagesChecked": True, "eventDetailLinksFound": -1,
            "eventDetailPagesFetched": "secret count",
            "htmlVisibleBillLeads": 100001,
            "candidatesDetected": None,
            "adapterDiagnostic": {"detailPagesRead": "bad"},
        })
        self.assertEqual(a["pagesChecked"], 0)
        self.assertEqual(a["eventDetailLinksFound"], 0)
        self.assertEqual(a["eventDetailPagesFetched"], 0)
        self.assertEqual(a["htmlVisibleBillLeads"], 0)
        self.assertEqual(a["detailsRead"], 0)
        self.assertEqual(a["candidatesDetected"], 0)
        self.assertNotIn("url", a)
        self.assertNotIn("artist", str(a))


    def test_osm_discovery_yield_is_private_and_cannot_approve(self):
        venues = {"schema": "grossesondes.concert.discovery.v1",
                  "catalogue": {"events": 379}, "venueChecks": [],
                  "partnerChecks": [], "candidates": []}
        tours = {"schema": "grossesondes.concert.discovery.v1",
                 "sourceChecks": [], "candidates": []}
        registry = {"schema": "grossesondes.concert.intake.v1",
                    "items": {"a": {"status": "pending_review"}}}
        osm = {"schema": "grossesondes.concert.discovery.v1",
               "publicationAllowed": False, "automaticPublication": False,
               "eligiblePhysicalVenues": 88,
               "sourceChecks": {"roomsConsidered": 5,
                                "namedOsmWebsitesVerified": 2,
                                "individualDetailsQueued": 11,
                                "detailPagesRead": 4,
                                "sourcesHeld": 3,
                                "untrustedUrl": "https://private.example/"},
               "triageCounts": {"genre_tag_review": 1},
               "candidates": [{"candidateId": "private-unpublished",
                               "sourceUrl": "https://secret.example/event",
                               "publicationAllowed": False,
                               "reviewRequired": True}]}
        kwargs = dict(osm_venues=osm,
                      osm_archive={"added": 1, "seenAgain": 2})
        report = m.build(venues, tours, registry,
                         {"results": [], "newApprovals": []},
                         {"needsReview": []}, [{"added": 2, "seenAgain": 3}],
                         "2026-11-21", **kwargs)
        self.assertEqual(report["osmEligibleVenues"], 88)
        self.assertEqual(report["osmSitesVerified"], 2)
        self.assertEqual(report["osmRoomsConsidered"], 5)
        self.assertEqual(report["osmDetailPagesQueued"], 11)
        self.assertEqual(report["osmDetailPagesRead"], 4)
        self.assertEqual(report["osmHeldSources"], 3)
        self.assertEqual(report["osmDiscoveryCandidates"], 1)
        self.assertEqual(report["osmNewPrivateCandidates"], 1)
        self.assertEqual(report["newPrivateCandidates"], 3)
        self.assertEqual(report["rediscoveredPrivateCandidates"], 5)
        self.assertEqual(report["actuallyPublishedByThisIntake"], 0)
        self.assertNotIn("https://", str(report))
        self.assertNotIn("private-unpublished", str(report))
        osm["sourceChecks"]["roomsConsidered"] = True
        self.assertEqual(m.describe_osm(osm, {"added": True})[
            "osmRoomsConsidered"], 0)
        self.assertEqual(m.describe_osm(osm, {"added": True})[
            "osmNewPrivateCandidates"], 0)
        osm["candidates"][0]["publicationAllowed"] = True
        with self.assertRaises(ValueError):
            m.describe_osm(osm, {"added": 1})
        with self.assertRaises(ValueError):
            m.describe_osm(None, {"added": 1})

    def test_open_world_counters_only_and_distinguish_missing_from_zero(self):
        report = {"schema": "grossesondes.concert.discovery.v1",
                  "sourceChannel": "open_world_research",
                  "publicationAllowed": False, "automaticPublication": False,
                  "sitesConsidered": 5, "batchWikidataSitesConsidered": 2,
                  "internationalPilotSitesConsidered": 1,
                  "internationalPilotCandidateCount": 1,
                  "candidates": [{"publicationAllowed": False, "reviewRequired": True,
                                  "sourceUrl": "https://private.example/"}]}
        result = m.describe_open_world(report)
        self.assertEqual(result["openWorldInternationalPilotCandidates"], 1)
        self.assertEqual(result["openWorldCandidates"], 1)
        self.assertNotIn("private.example", str(result))
        for invalid in (None, {}, dict(report, internationalPilotSitesConsidered=2),
                        dict(report, internationalPilotSitesConsidered=True),
                        dict(report, publicationAllowed=True),
                        dict(report, internationalPilotSitesConsidered=0)):
            self.assertTrue(all(v is None for v in m.describe_open_world(invalid).values()))
        zero = dict(report, internationalPilotSitesConsidered=0,
                    internationalPilotCandidateCount=0, candidates=[])
        self.assertEqual(m.describe_open_world(zero)["openWorldInternationalPilotCandidates"], 0)


    def test_openagenda_incremental_yield_and_all_archive_totals(self):
        leads = [{"publicationAllowed": False, "reviewRequired": True,
                  "sourceUrl": "https://private.example/"}
                 for _ in range(4)]
        oa = {"schema": "grossesondes.concert.discovery.v1",
              "publicationAllowed": False, "automaticPublication": False,
              "candidates": leads, "odsCandidateCount": 3,
              "failedPublicIndexRequests": 1,
              "directOpenAgenda": {"status": "read", "agendasRead": 1,
                                   "pagesRead": 2, "heldRows": 1,
                                   "truncated": False, "candidateCount": 2,
                                   "additionalCandidates": 1,
                                   "secret": "oa_pk_example_should_not_escape"}}
        discovery = {"schema":"grossesondes.concert.discovery.v1","candidates":[]}
        registry = {"schema":"grossesondes.concert.intake.v1","items":{}}
        archive = {"added": 1, "seenAgain": 3}
        extra = {"festivalReferrals":{"added":2,"seenAgain":1},
                 "municipalReferrals":{"added":3,"seenAgain":2},
                 "publishedFestivals":{"added":0,"seenAgain":1}}
        result = m.build(discovery, discovery, registry, {"results":[]},
                         {"needsReview":[]}, [{"added":4,"seenAgain":5}],
                         "2026-12-14", openagenda=oa, openagenda_archive=archive,
                         referral_archives=extra)
        a = result["openAgendaDiscovery"]
        self.assertEqual(a["directCandidateCount"],2)
        self.assertEqual(a["directAdditionalCandidates"],1)
        self.assertEqual(a["newPrivateCandidates"],1)
        self.assertEqual(result["newPrivateCandidates"],10)
        self.assertEqual(result["rediscoveredPrivateCandidates"],12)
        self.assertTrue(result["additionalArchiveCoverageComplete"])
        self.assertNotIn("oa_pk_",str(result))
        self.assertNotIn("https://",str(result))
        self.assertEqual(result["actuallyPublishedByThisIntake"],0)

    def test_missing_and_inconsistent_openagenda_metrics_are_not_zero(self):
        self.assertIsNone(m.describe_openagenda(None,None)["candidateCount"])
        oa = {"schema":"grossesondes.concert.discovery.v1",
              "publicationAllowed":False,"automaticPublication":False,
              "candidates":[],"odsCandidateCount":0,
              "directOpenAgenda":{"status":"not_configured","candidateCount":0,
                                  "additionalCandidates":0}}
        report = m.describe_openagenda(oa,{"added":0,"seenAgain":0})
        self.assertEqual(report["directStatus"],"not_configured")
        self.assertEqual(report["directAdditionalCandidates"],0)
        self.assertEqual(report["newPrivateCandidates"],0)
        bad = dict(oa,directOpenAgenda={"status":"read","candidateCount":True,
                                         "additionalCandidates":3})
        report = m.describe_openagenda(bad,{"added":4,"seenAgain":0})
        self.assertIsNone(report["directAdditionalCandidates"])
        self.assertIsNone(report["newPrivateCandidates"])
        self.assertIsNone(m._archive_counts({"added":True,"seenAgain":0}))

    def test_rejects_broken_or_missing_source_payload(self):
        with self.assertRaises(ValueError):
            m.build({"schema": "other"}, {}, {}, {}, {}, [], "2026-11-09")


class RobotsObservationMetricsTests(unittest.TestCase):
    def observation(self):
        return {
            "mode": "shadow_only", "additionalNetworkRequests": 0,
            "checks": 5, "sameDecision": 1,
            "legacyAllowedCommonHeld": 1, "legacyHeldCommonAllowed": 1,
            "legacyAllowedCommonDeferred": 1, "legacyHeldCommonDeferred": 0,
            "observationErrors": 1, "differenceChecksBeyondCap": 0,
            "commonOutcomes": {"ROBOTS_ALLOWED": 2, "ROBOTS_DISALLOWED": 1,
                               "ROBOTS_ALLOWED_WITH_DELAY": 1,
                               "ROBOTS_OBSERVATION_UNAVAILABLE": 1},
            "differencesByOriginDigest": {
                "a" * 64: {"legacyAllowedCommonHeld": 1},
                "b" * 64: {"legacyHeldCommonAllowed": 1,
                           "legacyAllowedCommonDeferred": 1,
                           "observationErrors": 1},
            },
        }

    def test_existing_private_report_keeps_observation_without_raw_data(self):
        raw = self.observation()
        raw["secret"] = "https://private.example/robots.txt"
        discovery = {"schema": "grossesondes.concert.discovery.v1",
                     "venueChecks": [], "candidates": [],
                     "robotsPolicyObservation": raw}
        report = m.build(discovery,
                         {"schema": "grossesondes.concert.discovery.v1", "candidates": []},
                         {"schema": "grossesondes.concert.intake.v1", "items": {}},
                         {"results": []}, {"needsReview": []}, [], "2026-12-14")
        observed = report["robotsPolicyObservation"]
        self.assertEqual(observed["status"], "observed")
        self.assertEqual(observed["legacyHeldCommonAllowed"], 1)
        self.assertEqual(observed["differencesByOriginDigest"],
                         raw["differencesByOriginDigest"])
        self.assertNotIn("private.example", str(report))
        self.assertEqual(report["actuallyPublishedByThisIntake"], 0)

    def test_actual_legacy_cache_summary_survives_private_metrics(self):
        import discover
        from unittest.mock import patch
        root = "https://rockfest.fr"
        cache = discover.RobotsObservationCache()
        with patch.object(discover, "download", return_value=(
                "User-agent: *\nDisallow: /private\nAllow: /private/public\n",
                root + "/robots.txt")) as fetch:
            self.assertTrue(discover.robots_allow(root + "/agenda", cache))
            self.assertFalse(discover.robots_allow(root + "/private/public", cache))
            fetch.assert_called_once()
        result = m.describe_robots_observation(
            {"robotsPolicyObservation": cache.summary()})
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["checks"], 2)
        self.assertEqual(result["legacyHeldCommonAllowed"], 1)
        self.assertEqual(result["sameDecision"], 1)
        self.assertNotIn(root, str(result))

    def test_cadence_duration_telemetry_survives_private_metrics(self):
        raw = self.observation()
        raw["cadenceChecksByIntervalBand"] = {
            "1-3": 0, "4-10": 0, "11-60": 1, "61-86400": 0}
        raw["cadenceSecondsByOriginDigest"] = {"b" * 64: 30}
        report = m.describe_robots_observation({"robotsPolicyObservation": raw})
        self.assertEqual(report["status"], "observed")
        self.assertEqual(report["cadenceDurationStatus"], "observed")
        self.assertEqual(report["cadenceSecondsByOriginDigest"], {"b" * 64: 30})
        self.assertEqual(report["cadenceChecksByIntervalBand"], raw["cadenceChecksByIntervalBand"])

    def test_invalid_duration_does_not_discard_base_observation(self):
        for durations in ({"b" * 64: True}, {"b" * 64: 86401},
                          {"https://private.fr": 30}, {}):
            raw = self.observation()
            raw["cadenceChecksByIntervalBand"] = {
                "1-3": 0, "4-10": 0, "11-60": 1, "61-86400": 0}
            raw["cadenceSecondsByOriginDigest"] = durations
            observed = m.describe_robots_observation({"robotsPolicyObservation": raw})
            self.assertEqual(observed["status"], "observed")
            self.assertEqual(observed["cadenceDurationStatus"], "invalid_observation")
            self.assertNotIn("cadenceSecondsByOriginDigest", observed)
        self.assertEqual(m.describe_robots_observation(
            {"robotsPolicyObservation": self.observation()})["cadenceDurationStatus"],
            "not_observed")

    def test_missing_and_measured_zero_are_distinct(self):
        self.assertEqual(m.describe_robots_observation({}), {"status": "not_observed"})
        raw = self.observation()
        for key in ("checks", *m.ROBOTS_BUCKETS):
            raw[key] = 0
        raw["commonOutcomes"] = {}
        raw["differencesByOriginDigest"] = {}
        observed = m.describe_robots_observation({"robotsPolicyObservation": raw})
        self.assertEqual(observed["status"], "observed")
        self.assertEqual(observed["checks"], 0)

    def test_invalid_payloads_never_escape_or_abort_metrics(self):
        raw = self.observation()
        cases = [
            None, {}, dict(raw, checks=True), dict(raw, checks=6),
            dict(raw, additionalNetworkRequests=1),
            dict(raw, commonOutcomes={"https://secret.example": 5}),
            dict(raw, differencesByOriginDigest={"https://secret.example": {}}),
            dict(raw, differencesByOriginDigest={"c" * 64: {"legacyAllowedCommonHeld": 2}}),
            dict(raw, differenceChecksBeyondCap=5),
        ]
        for invalid in cases:
            with self.subTest(invalid=invalid):
                self.assertEqual(m.describe_robots_observation(
                    {"robotsPolicyObservation": invalid}), {"status": "invalid_observation"})

    def test_bounded_overflow_and_partial_error_observation(self):
        raw = self.observation()
        raw["differencesByOriginDigest"] = {"a" * 64: {"legacyAllowedCommonHeld": 1}}
        raw["differenceChecksBeyondCap"] = 3
        self.assertEqual(m.describe_robots_observation(
            {"robotsPolicyObservation": raw})["status"], "observed")
        raw["commonOutcomes"].pop("ROBOTS_OBSERVATION_UNAVAILABLE")
        self.assertEqual(m.describe_robots_observation(
            {"robotsPolicyObservation": raw})["status"], "observed")


class ShortCadencePrivateMetricsTests(unittest.TestCase):
    def test_pilot_report_preserves_only_valid_numeric_telemetry(self):
        value = {"status": "observed", "mode": "short_cadence_pilot",
                 "originDigest": "a" * 64, "intervalSeconds": 3,
                 "waitedRequests": 6, "waitedSeconds": 18.0,
                 "url": "https://private.fr/"}
        out = m.describe_short_cadence_pilot({"shortCadencePilot": value})
        self.assertEqual(out["waitedSeconds"], 18.0)
        self.assertEqual(out["originDigest"], "a" * 64)
        self.assertNotIn("url", out)
        for key, bad in (("intervalSeconds", 4), ("waitedRequests", True),
                         ("originDigest", "https://private.fr/"),
                         ("waitedSeconds", float("inf"))):
            self.assertEqual(m.describe_short_cadence_pilot({
                "shortCadencePilot": dict(value, **{key: bad})}),
                {"status": "invalid_observation"})

    def test_two_origin_report_totals_and_validation(self):
        rows = [
            {"originDigest": "a" * 64, "intervalSeconds": 1,
             "waitedRequests": 5, "waitedSeconds": 4.914},
            {"originDigest": "b" * 64, "intervalSeconds": 3,
             "waitedRequests": 10, "waitedSeconds": 29.5, "url": "https://private.fr/"},
        ]
        value = {"status": "observed", "mode": "short_cadence_group", "origins": rows,
                 "waitedSeconds": 999}
        report = m.describe_short_cadence_pilot({"shortCadencePilot": value})
        self.assertEqual(report["status"], "observed")
        self.assertEqual(report["waitedRequests"], 15)
        self.assertEqual(report["waitedSeconds"], 34.414)
        self.assertEqual(len(report["origins"]), 2)
        self.assertNotIn("url", report["origins"][1])
        for bad in ([rows[0], rows[0]], rows[:1], rows + rows,
                    [rows[0], dict(rows[1], intervalSeconds=10)]):
            self.assertEqual(m.describe_short_cadence_pilot({
                "shortCadencePilot": dict(value, origins=bad)}),
                {"status": "invalid_observation"})

    def test_disabled_missing_and_no_eligible_origin(self):
        self.assertEqual(m.describe_short_cadence_pilot({}),
                         {"status": "not_observed"})
        for status in ("not_requested", "no_eligible_origin"):
            self.assertEqual(m.describe_short_cadence_pilot({
                "shortCadencePilot": {"status": status, "unexpected": "private"}}),
                {"status": status})


if __name__ == "__main__":
    unittest.main()
