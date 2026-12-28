"""Fixed edition polling must consume only the existing weekly regular slot."""
from datetime import datetime, timezone, timedelta
from unittest import TestCase
from unittest.mock import patch

from scripts import music_summer_breeze_schedule as schedule
from scripts import music_booking_roster_schedule as booking
from scripts import music_wacken_ticket_schedule as wacken
from scripts import music_summer_breeze_private_research as memory
from scripts import music_summer_breeze_preview as reader
from test_music_summer_breeze_preview import page

DAY = datetime(2026, 12, 30, 14, 49, tzinfo=timezone.utc)
NOW = int(DAY.timestamp())


class SummerBreezeScheduleTests(TestCase):
    def test_one_weekly_slot_no_booking_overlap(self):
        times = [NOW+i*7200 for i in range(84)]
        self.assertEqual(sum(schedule.priority_slot(t) for t in times), 1)
        self.assertFalse(any(schedule.priority_slot(t) and booking.priority_slot(t)
                             for t in times))
        self.assertFalse(any(schedule.priority_slot(t) and wacken.priority_slot(t) for t in times))
        self.assertFalse(schedule.priority_slot(NOW-1))
        self.assertTrue(schedule.priority_slot(NOW+1800))

    def test_no_read_outside_slot_or_after_transition_or_edition(self):
        with patch.object(schedule.storage,"prior") as prior:
            self.assertFalse(schedule.due(None,None,now=NOW-7200))
            self.assertFalse(schedule.due(None,None,now=NOW,last_transition=NOW))
            after = int(datetime(2027,8,25,14,49,tzinfo=timezone.utc).timestamp())
            self.assertFalse(schedule.due(None,None,now=after))
            prior.assert_not_called()

    def test_duplicate_revision_and_capacity(self):
        snapshot = {"source":reader.SOURCE,"declaredEdition":reader.EDITION,
                    "observedOn":DAY.date().isoformat()}
        with patch.object(schedule.storage,"prior",return_value=(None,{"snapshots":{"a":snapshot}})):
            self.assertFalse(schedule.due(None,None,now=NOW))
            self.assertTrue(schedule.due(None,None,now=NOW+7*86400))
        with patch.object(schedule.storage,"prior",return_value=(None,{"snapshots":{
                str(i):snapshot for i in range(memory.MAX_SNAPSHOTS)}})):
            self.assertFalse(schedule.due(None,None,now=NOW+7*86400))
