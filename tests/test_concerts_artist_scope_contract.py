"""Offline independent Publisher contract tests; no private registry trusted."""
import copy
import unittest

from scripts import concert_artist_scope_contract as contract
from scripts.concerts_cloud_sync import generic_publisher_genre_attested


CATALOGUE = {
    "schemaVersion": 1,
    "artists": [
        {"id": "band-a", "name": "Example Band", "aliases": ["Example"]},
        {"id": "band-b", "name": "Other Band", "aliases": []},
    ],
    "events": [{
        "id": "old-show", "artistIds": ["band-a"],
        "title": "Example Band", "genres": ["Death Metal"],
        "status": "confirmed",
    }],
}


def verify(cat=CATALOGUE, **changes):
    kwargs = dict(artist_id="band-a", source_event_id="old-show",
                  proposed_event_id="new-show",
                  official_artist_names=["Example Band", "Other Band"],
                  genre_attested=generic_publisher_genre_attested)
    kwargs.update(changes)
    return contract.verify_published_artist_admission(cat, **kwargs)


class ArtistScopeContractTests(unittest.TestCase):
    def test_exact_independently_named_artist_is_admitted_without_new_genre(self):
        before = copy.deepcopy(CATALOGUE)
        result = verify()
        self.assertEqual(result["artistId"], "band-a")
        self.assertEqual(result["sourceEventId"], "old-show")
        self.assertEqual(result["scope"], "artist_music_only")
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertNotIn("genres", result)
        self.assertEqual(before, CATALOGUE)
        self.assertEqual(verify(official_artist_names=["EXAMPLE"])["artistId"], "band-a")

    def test_no_self_admission_or_unrelated_bill(self):
        for changes in (
            {"proposed_event_id": "old-show"},
            {"source_event_id": "missing"},
            {"official_artist_names": ["Other Band"]},
            {"official_artist_names": ["Example Band", "Example"]},
            {"official_artist_names": ["Example Band Tribute"]},
            {"official_artist_names": ["Éxample Band"]},
            {"artist_id": "band-b"},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    verify(**changes)

    def test_historical_event_must_be_unambiguous_confirmed_relevant_solo_bill(self):
        for changes in (
            {"artistIds": ["band-a", "band-b"]},
            {"title": "Other Band"},
            {"status": "announced"},
            {"status": "cancelled"},
            {"genres": ["Hardcore Techno"]},
            {"genres": ["Jazz"]},
            {"genres": ["Death Metal", "Hardcore Techno"]},
            {"genres": []},
        ):
            with self.subTest(changes=changes):
                cat = copy.deepcopy(CATALOGUE)
                cat["events"][0].update(changes)
                with self.assertRaises(ValueError):
                    verify(cat)

    def test_retirement_exclusion_collision_and_duplicate_receipt_rejected(self):
        for scenario in ("retirement", "exclusion", "collision", "duplicate"):
            with self.subTest(scenario=scenario):
                cat = copy.deepcopy(CATALOGUE)
                if scenario == "retirement":
                    cat["retiredArtistIds"] = ["band-a"]
                elif scenario == "exclusion":
                    cat["editorialExclusions"] = [{"eventId": "old-show"}]
                elif scenario == "collision":
                    cat["artists"][1]["aliases"] = ["Éxample Band"]
                else:
                    cat["events"].append(copy.deepcopy(cat["events"][0]))
                with self.assertRaises(ValueError):
                    verify(cat)


if __name__ == "__main__":
    unittest.main()
