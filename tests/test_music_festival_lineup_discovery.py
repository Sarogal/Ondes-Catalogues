"""Offline discovery plan; genuine common index, no publication authority."""
import copy
import datetime as dt
import unittest

from scripts import music_festival_lineup_discovery as discovery
from test_music_common_name_index import build, CAT

TODAY = dt.date(2026, 12, 17)


def festival(slug, lineup, *, end="2027-07-01", status="Confirmé", source="https://example.org/programme"):
    return {"slug": slug, "lineup": lineup, "endDate": end,
            "status": status, "source": source, "styles": "Metal"}


def plan(*rows, idx=None):
    return discovery.plan({"schema": 1, "festivals": list(rows)},
                          build() if idx is None else idx, today=TODAY)


class FestivalLineupDiscoveryTests(unittest.TestCase):
    def test_existing_admission_is_only_a_candidate(self):
        r = plan(festival("one", ["Local Band", "Unknown Band", "Example Band"]))
        self.assertEqual(r["statusCounts"]["accepted_identity_candidate"], 2)
        self.assertEqual(r["statusCounts"]["unknown"], 1)
        self.assertFalse(r["admissionAllowed"])
        self.assertFalse(r["eventPublicationAllowed"])
        self.assertTrue(all(x["requiresIndependentIdentity"] and
                            x["requiresIndependentMusicalScope"] and
                            not x["admissionAllowed"] for x in r["observations"]))

    def test_multiple_sightings_and_exact_name_dedup(self):
        a = festival("a", ["New Band", "new band", "Solo"])
        b = festival("b", ["NEW BAND"], end="2027-08-01")
        r = plan(a, b)
        self.assertEqual(r["lineupSlots"], 3)
        self.assertEqual(r["distinctNames"], 2)
        first = r["observations"][0]
        self.assertEqual(first["nameKey"], "new band")
        self.assertEqual(len(first["observations"]), 2)
        self.assertEqual(first["observations"][0]["names"], ["New Band", "new band"])
        self.assertEqual(r, plan(b, a))

    def test_folded_variants_are_not_merged(self):
        r = plan(festival("a", ["Local Band", "Locál Band"]))
        self.assertEqual(r["distinctNames"], 2)
        self.assertEqual(r["statusCounts"]["ambiguous"], 2)

    def test_known_homonym_and_revoked_history(self):
        current = copy.deepcopy(CAT)
        current["artists"].append({"id": "other", "name": "Example Bánd", "aliases": []})
        current["editorialExclusions"] = [{"eventId": "old"}]
        r = plan(festival("a", ["Example Band", "Local Band"]), idx=build(current))
        self.assertEqual(r["statusCounts"]["ambiguous"], 1)
        self.assertEqual(r["statusCounts"]["known_not_accepted"], 1)

    def test_past_cancelled_and_unparseable_editions_excluded(self):
        r = plan(festival("old", ["Old"], end="2026-01-01"),
                 festival("cancelled", ["Cancelled"], status="Annulé"),
                 festival("bad", ["Bad"], end="unknown"),
                 festival("future", ["Future"], status="Annoncé"))
        self.assertEqual(r["upcomingFestivals"], 1)
        self.assertEqual(r["invalidDates"], 1)
        self.assertEqual(r["observations"][0]["nameKey"], "future")

    def test_missing_source_and_invalid_labels_never_admit(self):
        r = plan(festival("a", ["Band", "", None, "A\nB"], source=None))
        self.assertEqual(r["invalidLabels"], 3)
        self.assertIsNone(r["observations"][0]["observations"][0]["sourceHint"])
        self.assertFalse(r["observations"][0]["admissionAllowed"])

    def test_duplicate_editions_fail_closed(self):
        with self.assertRaises(ValueError):
            plan(festival("a", ["One"]), festival("a", ["Two"]))

    def test_reviewed_policy_is_observation_only(self):
        from test_music_festival_trust_policy import fixture
        policy = fixture()
        entry = policy["editions"][2]
        row = dict(entry, status="Confirmé", lineup=["Unknown Band"])
        result = discovery.plan({"schema": 1, "festivals": [row]},
                                build(), today=TODAY, policy=policy)
        candidate = result["observations"][0]
        self.assertEqual(candidate["status"], "unknown")
        self.assertEqual(candidate["observations"][0]["festivalScopePolicy"],
                         "specialized_scope_candidate")
        self.assertFalse(candidate["admissionAllowed"])
        self.assertTrue(candidate["requiresIndependentMusicalScope"])

    def test_inputs_not_mutated(self):
        row = festival("one", ["Local Band"])
        original = copy.deepcopy(row)
        plan(row)
        self.assertEqual(row, original)


if __name__ == "__main__":
    unittest.main()
