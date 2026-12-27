"""Offline weekly schedule, bounded transport and real private Git transition."""
from datetime import datetime, timezone
from pathlib import Path
import unittest
from unittest.mock import patch, Mock

from scripts import music_booking_roster_schedule as schedule
from scripts import music_wikidata_protected_booking as booking
from scripts import music_wikidata_remote_lease as lease
from scripts import music_booking_roster_memory as memory
from scripts import music_booking_roster_html as reader
from scripts import music_booking_roster_discovery as discovery
from scripts.music_international_admission_client import ServiceHeld
from test_music_booking_roster_html import page, card
import test_music_wikidata_remote_lease as fixtures

MONDAY = int(datetime(2026, 12, 7, 14, 49, tzinfo=timezone.utc).timestamp())
DAY = datetime.fromtimestamp(MONDAY, timezone.utc).date()


def observation():
    return reader.preview_html(page(card()), source_url=discovery.ROSTER_URL,
                               observed_on=DAY, today=DAY, name_index=booking.UnqualifiedIndex())


class BookingScheduleTests(unittest.TestCase):
    def test_exactly_one_of_84_existing_slots(self):
        for i in range(84):
            now = MONDAY + i*7200
            self.assertEqual(schedule.priority_slot(now), i == 0)
        self.assertTrue(schedule.priority_slot(MONDAY+1800))
        self.assertFalse(schedule.priority_slot(MONDAY-1))

    def test_due_requires_absent_or_seven_day_old_memory_and_room(self):
        with patch.object(schedule.remote, "booking_prior", return_value=(None,memory.empty())) as prior:
            self.assertFalse(schedule.due(None,None,now=MONDAY+7200))
            self.assertFalse(schedule.due(None,None,now=MONDAY+3600,last_transition=MONDAY+1))
            prior.assert_not_called()
            self.assertTrue(schedule.due(None,None,now=MONDAY))
        recent = memory.observe(memory.empty(), observation(), today=DAY)
        with patch.object(schedule.remote, "booking_prior", return_value=(b"fixture",recent)):
            self.assertFalse(schedule.due(None,None,now=MONDAY))
            self.assertTrue(schedule.due(None,None,now=MONDAY+7*86400))
            with patch.object(memory,"MAX_SNAPSHOTS",1):
                self.assertFalse(schedule.due(None,None,now=MONDAY+7*86400))

    def test_worker_hints_and_hold(self):
        transport = Mock()
        transport.collect.return_value = observation()
        result = booking.collect(DAY,transport=transport)
        self.assertEqual(result["retryAfter"],0)
        self.assertEqual(result["report"]["plan"]["admissionsAdded"],0)
        self.assertIsInstance(transport.collect.call_args.kwargs["name_index"],booking.UnqualifiedIndex)
        transport.collect.side_effect = ServiceHeld("necrofury_roster","http_429",7200)
        self.assertEqual(booking.collect(DAY,transport=transport),{"report":None,"retryAfter":7200})
        with self.assertRaises(ValueError):
            booking.read_response({"report":observation(),"retryAfter":7200},today=DAY)

    def test_metrics_refuse_false_admissions_and_impossible_counts(self):
        booking.validate_metrics({"bookingProfilesObserved":1,"bookingSnapshotsAdded":1,"serviceHeld":False})
        booking.validate_metrics({"bookingProfilesObserved":0,"bookingSnapshotsAdded":0,"serviceHeld":True})
        for row in ({"bookingProfilesObserved":0,"bookingSnapshotsAdded":1,"serviceHeld":True},
                    {"bookingProfilesObserved":101,"bookingSnapshotsAdded":1,"serviceHeld":False},
                    {"bookingProfilesObserved":True,"bookingSnapshotsAdded":1,"serviceHeld":False}):
            with self.assertRaises(ValueError):
                booking.validate_metrics(row)


class BookingAdapterTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.RemoteLeaseTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.repo = self.fixture.repo
        self.public = self.fixture.root / "public"
        self.public.mkdir()
        self.public_base = "a"*40
        self.remote_head = lease.remote_head

    def execute(self, response):
        receipt = lease.acquire(self.repo, self.remote_head(self.repo), "name_research",
                                now=MONDAY, external_hold_until=0)
        def head(repo):
            return self.public_base if Path(repo)==self.public else self.remote_head(repo)
        def worker(argv, *, cwd, output, timeout, env):
            self.assertEqual(argv[-2], DAY.isoformat())
            self.assertEqual(cwd,self.public)
            self.assertLessEqual(timeout,180)
            self.assertNotIn("GIT_CONFIG_VALUE_0",env)
            self.assertNotIn("GITHUB_TOKEN",env)
            Path(argv[-1]).write_bytes(booking.git_store.encode(response))
        with patch.object(booking.remote,"remote_head",side_effect=head), \
             patch.object(booking.preflight.publisher,"load"), \
             patch.object(booking.bounded,"run",side_effect=worker) as run:
            result = booking.execute(receipt,self.public,self.public_base,clock=lambda:MONDAY+1)
        run.assert_called_once()
        return result

    def test_bounded_child_to_committed_private_observation(self):
        result = self.execute({"report":observation(),"retryAfter":0})
        self.assertEqual(result,{"bookingProfilesObserved":1,"bookingSnapshotsAdded":1,
                                 "serviceHeld":False,"eventPublicationAllowed":False})
        head = self.remote_head(self.repo)
        raw = lease.match.committed_bytes(self.repo,head,lease.match.BOOKING_ROSTER_TARGET)
        self.assertEqual(len(lease.git_store.decode(raw)["snapshots"]),1)
        self.assertIsNone(lease.storage.load(self.repo,head)[0]["reservation"])

    def test_held_child_commits_only_shared_gate(self):
        result = self.execute({"report":None,"retryAfter":7200})
        self.assertTrue(result["serviceHeld"])
        head = self.remote_head(self.repo)
        self.assertIsNone(lease.match.committed_bytes(self.repo,head,lease.match.BOOKING_ROSTER_TARGET))
        self.assertEqual(lease.storage.load(self.repo,head)[0]["nextAllowedAt"],MONDAY+7201)

    def test_production_report_only_aggregate(self):
        from scripts import music_wikidata_production_report as contract
        report = {"mode":"execute","action":"name_research","status":"completed",
                  "reservationWritten":True,"reservationRecovered":False,"historyWritten":False,
                  "archiveAuthenticated":False,"eventPublicationAllowed":False,
                  "bookingProfilesObserved":44,"bookingSnapshotsAdded":1,"serviceHeld":False}
        self.assertEqual(contract.validate(report),report)
        with self.assertRaises(ValueError):
            contract.validate(dict(report,admissionsAdded=44))
