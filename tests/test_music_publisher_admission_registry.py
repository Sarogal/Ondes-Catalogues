"""Offline tests of the Publisher-owned durable admission state transition."""
import copy
import unittest

from scripts import music_publisher_admission_registry as registry
from scripts.concerts_cloud_sync import generic_publisher_genre_attested

CAT = {"schemaVersion": 1,
       "artists": [{"id": "a", "name": "Example Band", "aliases": ["Example"]},
                   {"id": "b", "name": "Other Band", "aliases": []}],
       "events": [{"id": "old", "title": "Example Band", "artistIds": ["a"],
                   "genres": ["Death Metal"], "status": "confirmed", "date": "2026-01-01"}]}
ROTATED = {"schemaVersion": 1, "artists": [], "events": []}
GENRE = generic_publisher_genre_attested


def advance(previous, catalogue):
    return registry.advance(previous, catalogue, genre_attested=GENRE)


def verify(state, catalogue=ROTATED, **changes):
    kwargs = dict(artist_id="a", source_event_id="old", proposed_event_id="new",
                  official_artist_names=["Example Band"], genre_attested=GENRE)
    kwargs.update(changes)
    return registry.verify(state, catalogue, **kwargs)


class DurableRegistryTests(unittest.TestCase):
    def test_rotation_and_idempotence(self):
        state = advance(registry.empty(), CAT)
        before = copy.deepcopy(state)
        self.assertEqual(len(state["snapshot"]["events"]), 1)
        self.assertEqual(advance(state, CAT), state)
        for _ in range(5):
            state = advance(state, ROTATED)
            self.assertEqual(state, before)
            self.assertFalse(verify(state)["eventPublicationAllowed"])
        self.assertNotIn("date", state["snapshot"]["events"][0])
        self.assertNotIn("genres", verify(state))

    def test_correction_and_retirement_survive_rotation(self):
        state = advance(registry.empty(), CAT)
        for scenario in ("genre", "lineup", "title", "status", "exclusion", "retirement", "rename"):
            with self.subTest(scenario=scenario):
                current = copy.deepcopy(CAT)
                if scenario == "genre":
                    current["events"][0]["genres"] = ["Jazz"]
                elif scenario == "lineup":
                    current["events"][0]["artistIds"].append("b")
                elif scenario == "title":
                    current["events"][0]["title"] = "Other Band"
                elif scenario == "status":
                    current["events"][0]["status"] = "cancelled"
                elif scenario == "exclusion":
                    current["editorialExclusions"] = [{"eventId": "old"}]
                    current["events"] = []
                elif scenario == "retirement":
                    current["retiredArtistIds"] = ["a"]
                    current["events"] = []
                else:
                    current["artists"][0]["name"] = "Different Band"
                    current["events"] = []
                updated = advance(state, current)
                updated = advance(updated, ROTATED)
                self.assertIn("old", updated["revokedEventIds"])
                with self.assertRaises(ValueError):
                    verify(updated)
                self.assertEqual(advance(updated, CAT)["snapshot"]["events"], [])

    def test_collision_persists_even_when_both_artists_rotate(self):
        state = advance(registry.empty(), CAT)
        other = {"schemaVersion": 1, "events": [],
                 "artists": [{"id": "c", "name": "Éxample Band"}]}
        state = advance(advance(state, other), ROTATED)
        with self.assertRaises(ValueError):
            verify(state)

    def test_no_inheritance_from_mixed_bill_or_private_status(self):
        for changes in ({"artistIds": ["a", "b"]}, {"genres": ["Hardcore Techno"]},
                        {"status": "announced"}, {"title": "Other Band"}):
            current = copy.deepcopy(CAT)
            current["events"][0].update(changes)
            self.assertEqual(advance(registry.empty(), current)["snapshot"]["events"], [])
        with self.assertRaises(ValueError):
            advance({"status": "accepted"}, CAT)
        with self.assertRaises(ValueError):
            advance(registry.empty(), {"publicationAllowed": False, "artists": []})

    def test_current_correction_or_self_admission_rejected_before_refresh(self):
        state = advance(registry.empty(), CAT)
        current = copy.deepcopy(CAT)
        current["events"][0]["genres"] = ["Jazz"]
        with self.assertRaises(ValueError):
            verify(state, current)
        with self.assertRaises(ValueError):
            verify(state, proposed_event_id="old")

    def test_stale_receipt_rejects_even_in_scope_genre_correction(self):
        state = advance(registry.empty(), CAT)
        current = copy.deepcopy(CAT)
        current["events"][0]["genres"] = ["Black Metal"]
        with self.assertRaises(ValueError):
            verify(state, current)
        current["events"][0]["genres"] = ["Death Metal"]
        current["events"][0]["date"] = "2027-01-01"
        self.assertFalse(verify(state, current)["eventPublicationAllowed"])

    def test_deterministic_nonmutating_and_duplicate_ids_rejected(self):
        current = copy.deepcopy(CAT)
        previous = registry.empty()
        before = copy.deepcopy((previous, current))
        state = advance(previous, current)
        self.assertEqual((previous, current), before)
        current["artists"].reverse()
        self.assertEqual(advance(previous, current), state)
        current["events"].append(copy.deepcopy(current["events"][0]))
        with self.assertRaises(ValueError):
            advance(previous, current)


if __name__ == "__main__":
    unittest.main()
