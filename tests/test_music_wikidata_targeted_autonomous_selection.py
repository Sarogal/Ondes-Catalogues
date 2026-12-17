"""Offline selection and aggregate reporting for targeted nominal operations."""
import datetime as dt
import unittest
from scripts import music_wikidata_common_preview as preview
from scripts import music_wikidata_production_report as production
from test_music_targeted_single_source_review import inputs
from test_music_targeted_admission_plan import DAY


class TargetedAutonomousSelectionTests(unittest.TestCase):
    def test_two_hour_slots_alternate_without_extra_lane(self):
        registry, names, single, reciprocal = inputs()
        names["dueNames"] = 8
        at = int(dt.datetime.combine(DAY, dt.time(0), tzinfo=dt.timezone.utc).timestamp())
        self.assertEqual(preview.name_action(registry,names,single,reciprocal,now=at),
                         "directory")
        self.assertEqual(preview.name_action(registry,names,single,reciprocal,now=at+6*3600),
                         "targeted")
        names["dueNames"] = 0
        self.assertEqual(preview.name_action(registry,names,single,reciprocal,now=at),
                         "targeted")
        registry["items"].clear()
        self.assertIsNone(preview.name_action(registry,names,single,reciprocal,now=at))
        names["dueNames"] = 2
        self.assertEqual(preview.name_action(registry,names,single,reciprocal,now=at+6*3600),
                         "directory")

    def report(self, **updates):
        value = {"mode":"execute","action":"name_research","status":"completed",
                 "archiveAuthenticated":False,"reservationWritten":True,
                 "historyWritten":False,"reservationRecovered":False,
                 "eventPublicationAllowed":False,"targetedOutcome":"admission_proposed",
                 "admissionsAdded":1,"serviceHeld":False}
        value.update(updates)
        return value

    def test_aggregate_metrics_only(self):
        report = self.report()
        self.assertEqual(production.validate(report), report)
        held = self.report(targetedOutcome="service_held",admissionsAdded=0,serviceHeld=True)
        self.assertEqual(production.validate(held), held)
        for bad in ({"admissionsAdded":2},{"admissionsAdded":True},
                    {"serviceHeld":True},{"artistName":"private"},
                    {"namesChecked":1},{"eventPublicationAllowed":True},
                    {"targetedOutcome":"private"}):
            with self.assertRaises(ValueError):
                production.validate(self.report(**bad))


    def test_festival_only_target_uses_existing_slot_not_new_lane(self):
        from test_music_targeted_admission_plan import festival_catalogue
        registry,names,single,reciprocal=inputs()
        registry["items"].clear()
        names["dueNames"]=0
        at=int(dt.datetime.combine(DAY,dt.time(0),tzinfo=dt.timezone.utc).timestamp())
        self.assertIsNone(preview.name_action(registry,names,single,reciprocal,now=at))
        self.assertEqual(preview.name_action(registry,names,single,reciprocal,now=at,
                         festivals=festival_catalogue("Example Band")),"targeted")


    def test_archive_only_target_uses_existing_name_slot(self):
        from test_music_targeted_admission_plan import historical_catalogue
        registry,names,single,reciprocal=inputs()
        registry["items"].clear()
        names["dueNames"]=0
        at=int(dt.datetime.combine(DAY,dt.time(0),tzinfo=dt.timezone.utc).timestamp())
        self.assertIsNone(preview.name_action(registry,names,single,reciprocal,now=at))
        self.assertEqual(preview.name_action(registry,names,single,reciprocal,now=at,
                         archive=historical_catalogue("Example Band")),"targeted")
