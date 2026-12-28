"""Common lane scheduling and recovery decisions, entirely offline."""
import unittest

from scripts import music_wikidata_common_planner as planner
from scripts import music_wikidata_shared_gate as gate
from scripts import musicbrainz_batch_pilot as batch
from scripts import music_international_admission_scheduler as reciprocal
from test_music_international_admission_contract import Q, M

NOW = 1796277600


class CommonPlannerTests(unittest.TestCase):
    def setUp(self):
        self.shared = gate.empty()
        self.batch = batch.empty()
        self.reciprocal = reciprocal.empty()
        self.ready = dict.fromkeys(gate.LANES, True)
        self.report = {"schema": "grossesondes.music.wikidata-hold-audit.v1",
                       "blockers": [], "nextKnownAllowedAt": 0,
                       "networkQualificationAllowed": False, "eventPublicationAllowed": False}

    def plan(self, *, now=NOW, archive=True, scheduled=True, qualified=False,
             priority_directory=False, priority_logo=False, priority_booking=False, priority_wacken=False, priority_summer_breeze=False):
        return planner.plan(self.report, self.shared, self.batch, self.reciprocal,
                            self.ready, now=now, archive_authenticated=archive,
                            scheduled=scheduled, qualified_bootstrap=qualified,
                            priority_directory=priority_directory, priority_logo=priority_logo,
                            priority_booking=priority_booking, priority_wacken=priority_wacken, priority_summer_breeze=priority_summer_breeze)

    def test_logo_priority_respects_batch_readiness_and_holds(self):
        self.assertEqual(self.plan(priority_logo=True)["lane"], "batch_qualification")
        self.assertEqual(self.plan(archive=False, qualified=True, priority_logo=True)["lane"],
                         "name_research")
        self.ready["name_research"] = False
        self.assertNotEqual(self.plan(archive=False, qualified=True, priority_logo=True)["lane"],
                            "name_research")
        self.ready["name_research"] = True
        self.report["nextKnownAllowedAt"] = NOW+1
        self.assertEqual(self.plan(priority_logo=True)["status"], "held")

    def test_batch_priority_requires_authenticated_archive(self):
        self.assertEqual(self.plan()["lane"], "batch_qualification")
        self.assertIn(self.plan(archive=False)["lane"], ("discovery", "name_research"))
        self.assertFalse(self.plan()["networkQualificationAllowed"])

    def test_regular_rotation_without_batch(self):
        self.ready["batch_qualification"] = False
        lanes = {self.plan(now=NOW+i*3600, scheduled=False)["lane"] for i in range(3)}
        self.assertEqual(lanes, set(planner.REGULAR))

    def test_qualified_pairs_get_alternate_two_hour_slots(self):
        self.ready["batch_qualification"] = False
        start = (NOW // 14400) * 14400
        for i in range(6):
            with self.subTest(slot=i):
                now = start + i * 7200
                expected = ("reciprocal_admission" if i % 2 == 0
                            else planner.REGULAR[(now // 3600) % 3])
                self.assertEqual(self.plan(now=now, qualified=True)["lane"], expected)
        ordinary_slots = {self.plan(now=start+i*7200, qualified=True)["lane"]
                          for i in (1, 3, 5)}
        self.assertEqual(ordinary_slots, set(planner.REGULAR))

    def test_directory_backlog_gets_one_extra_slot_without_starving_other_lanes(self):
        self.ready["batch_qualification"] = False
        start = (NOW // 43200) * 43200
        expected = ["name_research", "reciprocal_admission", "reciprocal_admission",
                    "discovery", "reciprocal_admission", "name_research"]
        actual = [self.plan(now=start+i*7200, qualified=True,
                            priority_directory=True)["lane"] for i in range(6)]
        self.assertEqual(actual, expected)
        for i in range(1,6):
            self.assertEqual(actual[i], self.plan(now=start+i*7200, qualified=True)["lane"])
        self.assertEqual(self.plan(now=start, scheduled=False,
                                   priority_directory=True)["lane"], "name_research")
        self.assertEqual(self.plan(now=start+43200, qualified=True,
                                   priority_directory=True)["lane"], "name_research")

    def test_directory_backlog_preserves_archive_hold_and_unready_lane(self):
        now = (NOW // 43200) * 43200
        self.assertEqual(self.plan(now=now, qualified=True,
                                   priority_directory=True)["lane"], "batch_qualification")
        self.ready["batch_qualification"] = False
        self.ready["name_research"] = False
        self.assertEqual(self.plan(now=now, qualified=True,
                                   priority_directory=True)["lane"], "reciprocal_admission")
        self.ready["name_research"] = True
        self.report["nextKnownAllowedAt"] = now+1
        self.assertEqual(self.plan(now=now, qualified=True,
                                   priority_directory=True)["status"], "held")

    def test_qualified_priority_preserves_batch_and_readiness(self):
        now = (NOW // 14400) * 14400
        self.assertEqual(self.plan(now=now, qualified=True)["lane"], "batch_qualification")
        self.ready["reciprocal_admission"] = False
        self.assertIn(self.plan(now=now, archive=False, qualified=True)["lane"],
                      ("discovery", "name_research"))

    def test_qualified_priority_preserves_global_hold_and_daily_limit(self):
        now = (NOW // 14400) * 14400
        self.report["nextKnownAllowedAt"] = now+1
        self.assertEqual(self.plan(now=now, qualified=True)["status"], "held")
        self.report["nextKnownAllowedAt"] = 0
        self.ready["batch_qualification"] = False
        self.reciprocal.update(day=reciprocal.day_for(now).isoformat(),
                               dailyAttempts=reciprocal.DAILY_LIMIT)
        result = self.plan(now=now, qualified=True)
        self.assertIn(result["lane"], ("discovery", "name_research"))
        self.assertFalse(result["networkQualificationAllowed"])
        self.assertFalse(result["eventPublicationAllowed"])

    def test_shared_daily_limit_excludes_batch(self):
        state, ticket = gate.reserve(self.shared, "batch_qualification", now=NOW-7200,
                                     external_hold_until=0)
        self.shared = gate.finish(state, ticket, now=NOW-7100)
        self.assertNotEqual(self.plan()["lane"], "batch_qualification")

    def test_global_hold_and_no_eligible_lane(self):
        self.report["blockers"] = ["name_research_cooldown"]
        self.assertEqual(self.plan()["status"], "held")
        self.report["blockers"] = []
        self.ready = dict.fromkeys(gate.LANES, False)
        self.assertEqual(self.plan()["status"], "not_due")

    def test_scheduled_reciprocal_guard_preserved(self):
        self.ready = dict.fromkeys(gate.LANES, False)
        self.ready["reciprocal_admission"] = True
        self.assertEqual(self.plan()["status"], "not_due")
        self.assertEqual(self.plan(scheduled=False)["lane"], "reciprocal_admission")

    def test_expired_shared_only_recovery_never_selects(self):
        self.shared, _ = gate.reserve(self.shared, "discovery", now=NOW,
                                      external_hold_until=0)
        self.assertEqual(self.plan()["status"], "held")
        report = self.plan(now=NOW+gate.TTL)
        self.assertEqual(report["recovery"], "shared_only")
        self.assertIsNone(report["lane"])

    def test_expired_reciprocal_requires_recovery(self):
        self.reciprocal, _ = reciprocal.reserve(self.reciprocal,
                             [{"wikidataId": Q, "musicbrainzId": M}], now=NOW)
        self.assertEqual(self.plan()["status"], "held")
        report = self.plan(now=NOW+reciprocal.SERVICE_COOLDOWN)
        self.assertEqual(report["recovery"], "reciprocal_pair")
        self.assertIsNone(report["lane"])

    def test_orphan_batch_gate_fails_closed(self):
        self.shared, _ = gate.reserve(self.shared, "batch_qualification", now=NOW,
                                      external_hold_until=0)
        self.assertEqual(self.plan(now=NOW+gate.TTL)["status"], "held")

    def test_booking_priority_uses_only_existing_name_lane_and_respects_holds(self):
        self.assertEqual(self.plan(priority_booking=True)["lane"], "batch_qualification")
        self.assertEqual(self.plan(archive=False, qualified=True, priority_booking=True)["lane"],
                         "name_research")
        self.ready["name_research"] = False
        self.assertNotEqual(self.plan(archive=False, qualified=True, priority_booking=True)["lane"],
                            "name_research")
        self.ready["name_research"] = True
        self.report["nextKnownAllowedAt"] = NOW+1
        self.assertEqual(self.plan(priority_booking=True)["status"], "held")

    def test_wacken_priority_uses_only_existing_name_lane_and_respects_holds(self):
        self.assertEqual(self.plan(priority_wacken=True)["lane"], "batch_qualification")
        self.assertEqual(self.plan(archive=False, qualified=True, priority_wacken=True)["lane"],
                         "name_research")
        self.ready["name_research"] = False
        self.assertNotEqual(self.plan(archive=False, qualified=True, priority_wacken=True)["lane"],
                            "name_research")
        self.ready["name_research"] = True
        self.report["nextKnownAllowedAt"] = NOW+1
        self.assertEqual(self.plan(priority_wacken=True)["status"], "held")

    def test_summer_breeze_priority_uses_only_existing_name_lane_and_respects_holds(self):
        self.assertEqual(self.plan(priority_summer_breeze=True)["lane"], "batch_qualification")
        self.assertEqual(self.plan(archive=False, qualified=True, priority_summer_breeze=True)["lane"],
                         "name_research")
        self.ready["name_research"] = False
        self.assertNotEqual(self.plan(archive=False, qualified=True, priority_summer_breeze=True)["lane"],
                            "name_research")
        self.ready["name_research"] = True
        self.report["nextKnownAllowedAt"] = NOW+1
        self.assertEqual(self.plan(priority_summer_breeze=True)["status"], "held")
