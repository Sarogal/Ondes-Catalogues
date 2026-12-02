import copy
import datetime as dt
import unittest

from scripts import music_publisher_admission_registry as registry
from scripts import music_publisher_festival_overlap_audit as audit
from test_music_publisher_admission_registry import CAT, GENRE

TODAY = dt.date(2026, 12, 2)


def fest(slug, lineup, status="Confirmé", end="2027-07-01"):
    return {"slug": slug, "status": status, "endDate": end, "lineup": lineup}


class FestivalOverlapTests(unittest.TestCase):
    def setUp(self):
        self.cat = copy.deepcopy(CAT)
        self.state = registry.advance(registry.empty(), self.cat, genre_attested=GENRE)

    def test_only_future_unique_names_and_no_authority(self):
        festivals = {"schema": 1, "festivals": [
            fest("future", ["Example Band", "EXAMPLE BAND", "Other Band"]),
            fest("all", ["Example Band"]),
            fest("past", ["Example Band"], end="2026-07-01"),
            fest("cancelled", ["Example Band"], status="Annulé"),
            fest("no-lineup", [])]}
        before = copy.deepcopy((self.state, self.cat, festivals))
        report = audit.measure(self.state, self.cat, festivals, TODAY)
        self.assertEqual(report["upcomingConfirmedOrAnnouncedFestivals"], 3)
        self.assertEqual(report["lineupSlots"], 3)
        self.assertEqual(report["slotsWithUniqueKnownName"], 3)
        self.assertEqual(report["slotsWithPotentialPriorScope"], 2)
        self.assertEqual(report["festivalsWithAllNamesPotentiallyCovered"], 1)
        self.assertFalse(report["identityAuthenticated"])
        self.assertFalse(report["publicationAllowed"])
        self.assertEqual(before, (self.state, self.cat, festivals))

    def test_archive_collision_and_alias_not_identity(self):
        self.cat["artists"].append({"id": "c", "name": "Éxample Band"})
        self.state = registry.advance(self.state, self.cat, genre_attested=GENRE)
        self.cat["artists"].pop()
        report = audit.measure(self.state, self.cat, {"schema": 1, "festivals": [
            fest("future", ["Example Band", "Example", "Other Band"])]}, TODAY)
        self.assertEqual(report["slotsWithAmbiguousName"], 1)
        self.assertEqual(report["slotsWithPotentialPriorScope"], 0)

    def test_duplicate_festivals_rejected(self):
        with self.assertRaises(ValueError):
            audit.measure(self.state, self.cat, {"schema": 1, "festivals": [
                fest("duplicate", ["Example Band"]), fest("duplicate", [])]}, TODAY)


if __name__ == "__main__":
    unittest.main()
