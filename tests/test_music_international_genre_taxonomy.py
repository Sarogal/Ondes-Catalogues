"""Offline tests of the exact reviewed international genre crosswalk."""
import copy
import unittest

from scripts import music_international_admission_contract as contract
from scripts import music_international_genre_taxonomy as taxonomy
from scripts.concerts_cloud_sync import generic_publisher_genre_attested
from test_music_international_admission_contract import WD, MB, item, verify


class TaxonomyTests(unittest.TestCase):
    def test_all_reviewed_genres_independently_pass_existing_publisher_scope(self):
        self.assertEqual(len(taxonomy.GENRES), 37)
        self.assertEqual(len(set(taxonomy.GENRES.values())), len(taxonomy.GENRES))
        for qid, label in taxonomy.GENRES.items():
            with self.subTest(qid=qid, label=label):
                self.assertTrue(generic_publisher_genre_attested([label]))
                wd, mb = copy.deepcopy((WD, MB))
                wd["claims"]["P136"] = [item("P136", qid)]
                mb["genres"] = [{"name": label, "count": 1}]
                self.assertEqual(verify(wd, mb)["genres"], [label])

    def test_subgenres_do_not_require_generic_parent(self):
        wd, mb = copy.deepcopy((WD, MB))
        wd["claims"]["P136"] = [item("P136", "Q483251")]
        mb["genres"] = [{"name": "Death Metal", "count": 2}]
        self.assertEqual(verify(wd, mb)["genres"], ["death metal"])
        mb["genres"] = [{"name": "heavy metal", "count": 2}]
        result = verify(wd, mb)
        self.assertEqual(result["genres"], ["death metal", "heavy metal"])
        self.assertEqual(result["genreConfidence"], "compatible_genres")

    def test_controlled_spelling_variants_not_fuzzy_genre_inheritance(self):
        for label, alias in (("pop punk", "pop-punk"), ("nu metal", "nü metal"),
                             ("neoclassical metal", "neo-classical metal"),
                             ("post-hardcore", "post hardcore")):
            self.assertTrue(taxonomy.matches(label, [alias]))
        for alias in ("hardcore", "hardcore techno", "punk", "hard rock"):
            self.assertFalse(taxonomy.matches("hardcore punk", [alias]))

    def test_electronic_contradictions_hold_even_with_matching_genre(self):
        for label in ("hardcore techno", "hardtek", "frenchcore", "hardcore electro",
                      "electronic hardcore", "hardcore edm", "gabber"):
            mb = copy.deepcopy(MB)
            mb["genres"].append({"name": label, "count": 1})
            with self.subTest(label=label), self.assertRaises(ValueError):
                verify(WD, mb)

    def test_hybrid_ragga_metal_with_supported_genres(self):
        # Skindred: public genre combination, synthetic identity fixture.
        wd, mb = copy.deepcopy((WD, MB))
        wd["claims"]["P136"] = [item("P136", "Q20378"),
                                   item("P136", "Q263734"),
                                   item("P136", "Q38848")]
        mb["genres"] = [{"name": label, "count": 2} for label in
                        ("alternative metal", "nu metal", "reggae rock",
                         "ragga metal", "reggae", "dubstep", "hip hop")]
        result = verify(wd, mb)
        self.assertEqual(result["genreConfidence"], "shared_genre")
        self.assertEqual(result["genres"], ["alternative metal", "heavy metal", "nu metal"])
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertTrue(taxonomy.matches("rap metal", ["rap-metal"]))
        self.assertFalse(taxonomy.matches("rap metal", ["rap"]))
        self.assertFalse(taxonomy.matches("funk metal", ["funk"]))

    def test_unknown_qid_or_broad_rock_cannot_admit(self):
        wd, mb = copy.deepcopy((WD, MB))
        wd["claims"]["P136"] = [item("P136", "Q11399")]
        mb["genres"] = [{"name": "rock", "count": 3}]
        with self.assertRaises(ValueError):
            verify(wd, mb)


if __name__ == "__main__":
    unittest.main()
