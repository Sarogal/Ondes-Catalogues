import copy
import datetime as dt
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "automation" / "concerts"))
from automation.concerts import adaptive_candidate_origins as origins, intake_archive, discover
from automation.common.source_transport_observation import new_cost

NOW = "2026-12-30T12:01:00+00:00"
OBS = "2026-12-30T12:00:00+00:00"


def candidate():
    return dict(candidateId="c1", source="fixture", sourceUrl="https://example.test/event",
                date="2027-01-21", name="Band", leadArtist="Band", venue="Venue", city="City",
                publicationAllowed=False, reviewRequired=True, reviewBucket="genre_unknown")


def check(sid, dispatches=1, **kw):
    cost = new_cost()
    cost["kinds"]["root"].update(logicalCalls=1, dispatches=dispatches)
    return dict(sourceId=sid, transportObservation=cost, **kw)


def report(c=None, source="a", checks=None):
    c = c or candidate()
    tracker = origins.Tracker()
    tracker.capture({"id": source}, c)
    checks = checks if checks is not None else [check(source)]
    return dict(schema=intake_archive.DISCOVERY_SCHEMA, generatedAt=OBS, scanSlot=0,
                candidates=[c], triageCounts={c["reviewBucket"]: 1}, venueChecks=checks,
                venueCandidateOrigins=tracker.export([c], [], checks))


class CandidateOriginsTests(unittest.TestCase):
    def test_exact_receipt_and_private_archive(self):
        d = report()
        before = copy.deepcopy(d)
        registry, _ = intake_archive.merge(None, d, NOW)
        row = registry["items"]["c1"]
        self.assertEqual(row["firstDiscoveryOrigin"], row["latestDiscoveryOrigin"])
        self.assertEqual(row["firstDiscoveryOrigin"]["sourceId"], "a")
        self.assertEqual(row["firstDiscoveryOrigin"]["observedAt"], OBS)
        self.assertEqual(d, before)
        self.assertFalse(row["candidate"]["publicationAllowed"])
        self.assertEqual(row["status"], "pending_review")

    def test_repeat_same_source_and_triage_fields(self):
        tracker = origins.Tracker()
        c = candidate()
        tracker.capture({"id": "a"}, c)
        tracker.capture({"id": "a"}, c)
        c["reviewBucket"] = "already_catalogued"
        c["possibleExistingConcert"] = True
        self.assertEqual(len(tracker.export([c], [], [check("a")])["bindings"]), 1)

    def test_two_sources_or_unknown_do_not_create_origin(self):
        for other in ("b", None):
            tracker = origins.Tracker()
            c = candidate()
            tracker.capture({"id": "a"}, c)
            tracker.capture({"id": other}, c)
            self.assertEqual(tracker.export([c], [], [check("a"), check("b")])["bindings"], [])

    def test_same_id_mutated_artist_or_date_is_ambiguous(self):
        tracker = origins.Tracker()
        c = candidate()
        tracker.capture({"id": "a"}, c)
        c["date"] = "2027-01-22"
        tracker.capture({"id": "a"}, c)
        self.assertEqual(tracker.export([c], [], [check("a")])["bindings"], [])

    def test_partner_or_api_collision(self):
        c = candidate()
        tracker = origins.Tracker()
        tracker.capture({"id": "a"}, c)
        self.assertEqual(tracker.export([c], [copy.deepcopy(c)], [check("a")])["bindings"], [])
        self.assertEqual(tracker.export([c, copy.deepcopy(c)], [], [check("a")])["bindings"], [])

    def test_no_real_dispatch_or_source_error(self):
        for checks in ([check("a", 0)], [check("a", error="failed")], [check("a"), check("a")]):
            registry, _ = intake_archive.merge(None, report(checks=checks), NOW)
            self.assertNotIn("firstDiscoveryOrigin", registry["items"]["c1"])

    def test_archive_rechecks_binding_tampered_identity(self):
        d = report()
        d["candidates"][0]["sourceUrl"] += "-changed"
        registry, _ = intake_archive.merge(None, d, NOW)
        self.assertNotIn("firstDiscoveryOrigin", registry["items"]["c1"])

    def test_duplicate_binding_or_future_observation(self):
        for change in ("duplicate", "future"):
            d = report()
            if change == "duplicate":
                d["venueCandidateOrigins"]["bindings"] *= 2
            else:
                d["generatedAt"] = "2027-01-01T00:00:00Z"
            registry, _ = intake_archive.merge(None, d, NOW)
            self.assertNotIn("firstDiscoveryOrigin", registry["items"]["c1"])

    def test_historical_row_no_backfill(self):
        d = report()
        legacy = {k: v for k, v in d.items() if k != "venueCandidateOrigins"}
        registry, _ = intake_archive.merge(None, legacy, NOW)
        next_registry, _ = intake_archive.merge(registry, d, NOW)
        row = next_registry["items"]["c1"]
        self.assertNotIn("firstDiscoveryOrigin", row)
        self.assertEqual(row["latestDiscoveryOrigin"]["sourceId"], "a")

    def test_first_receipt_immutable_latest_unknown_and_rejection_preserved(self):
        registry, _ = intake_archive.merge(None, report(), NOW)
        registry["items"]["c1"]["status"] = "rejected"
        later, _ = intake_archive.merge(registry, report(source="b"), NOW)
        row = later["items"]["c1"]
        self.assertEqual(row["status"], "rejected")
        self.assertEqual(row["firstDiscoveryOrigin"]["sourceId"], "a")
        self.assertEqual(row["latestDiscoveryOrigin"]["sourceId"], "b")
        legacy = report()
        legacy.pop("venueCandidateOrigins")
        final, _ = intake_archive.merge(later, legacy, NOW)
        self.assertNotIn("latestDiscoveryOrigin", final["items"]["c1"])
        self.assertEqual(final["items"]["c1"]["firstDiscoveryOrigin"]["sourceId"], "a")

    def test_scan_capture_on_real_existing_adapter_route(self):
        source = {"id": "a", "name": "Fixture", "url": "https://example.test/agenda",
                  "priority": "P1", "adapter": discover.organizer_visible_itinerary.PROFILE}
        c = candidate()
        c["ticketUrl"] = "https://example.test/ticket"
        tracker = origins.Tracker()
        checks = []
        # The existing transport measurement is explicitly simulated, no network.
        def fetch(url, *args, **kwargs):
            from source_transport_observation import measure_download
            with measure_download() as h:
                h.row["dispatches"] += 1
            return "<html/>", url
        with mock.patch.object(discover, "robots_allow", return_value=True), \
             mock.patch.object(discover, "download", side_effect=fetch) as reader, \
             mock.patch.object(discover.organizer_visible_itinerary, "scan", return_value=[c]), \
             mock.patch.object(discover, "mark_match", return_value={"possibleExistingConcert": False,
                     "sameCityArtistCollisionAdvisory": False}):
            out = discover.scan_venues({"venues": [source]}, {}, dt.date(2026, 12, 30),
                                       checks, origin_tracker=tracker)
        self.assertEqual(reader.call_count, 1)
        self.assertEqual(len(out), 1)
        self.assertEqual(tracker.export(out, [], checks)["bindings"][0]["sourceId"], "a")

    def test_deferred_rss_retains_original_source_not_last_agenda(self):
        a = dict(id="a", name="First Fixture", url="https://example.test/a", priority="P1")
        b = dict(id="b", name="Second Fixture", url="https://example.test/b", priority="P1")
        a["adapter"] = b["adapter"] = discover.organizer_visible_itinerary.PROFILE
        tracker, checks = origins.Tracker(), []
        c = candidate()
        stats = dict(attempted=0, dated=0, held=0)
        def fetch(url, *args, **kwargs):
            from source_transport_observation import measure_download
            with measure_download() as h:
                h.row["dispatches"] += 1
            return "<html/>", url
        with mock.patch.object(discover, "robots_allow", return_value=True), \
             mock.patch.object(discover, "download", side_effect=fetch) as reader, \
             mock.patch.object(discover.organizer_visible_itinerary, "scan", return_value=[]), \
             mock.patch.object(discover.official_rss_jsonld_bridge, "select_venue_probes",
                               return_value=[(a, a["url"], stats, {"sourceUrl": c["sourceUrl"]})]), \
             mock.patch.object(discover.official_rss_jsonld_bridge, "candidate_from_event_page", return_value=c):
            out = discover.scan_venues({"venues": [a, b]}, {}, dt.date(2026, 12, 30), checks,
                                       origin_tracker=tracker)
        self.assertEqual(reader.call_count, 3)
        self.assertEqual(stats["dated"], 1)
        self.assertEqual(tracker.export(out, [], checks)["bindings"][0]["sourceId"], "a")
