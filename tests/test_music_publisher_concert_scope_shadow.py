"""No event authority from independently stored solo musical scope."""
import copy
import unittest

from scripts import music_publisher_admission_registry as registry
from scripts import music_publisher_concert_scope_shadow as shadow
from test_music_publisher_admission_registry import CAT, GENRE


class ScopeShadowTests(unittest.TestCase):
    def setUp(self):
        self.current = copy.deepcopy(CAT)
        self.state = registry.advance(registry.empty(), self.current, genre_attested=GENRE)

    def test_one_artist_never_admits_the_other_or_the_event(self):
        result = shadow.scope_for_bill(self.state, self.current, proposed_event_id="new",
                                      artist_ids=["a", "b"],
                                      independently_verified_names=["Example Band", "Other Band"],
                                      genre_attested=GENRE)
        self.assertEqual([p["artistId"] for p in result["proofs"]], ["a"])
        self.assertFalse(result["allArtistsCovered"])
        self.assertFalse(result["eventPublicationAllowed"])

    def test_wrong_name_and_self_proof_refused(self):
        for name, eid in (("Other Band", "new"), ("Example Band", "old")):
            result = shadow.scope_for_bill(self.state, self.current, proposed_event_id=eid,
                                          artist_ids=["a"], independently_verified_names=[name],
                                          genre_attested=GENRE)
            self.assertEqual(result["proofs"], [])

    def test_real_benchmark_does_not_change_catalogue(self):
        self.current["events"].append({"id": "multi", "artistIds": ["a", "b"],
                                      "status": "confirmed", "title": "Example Band + Other Band"})
        before = copy.deepcopy((self.state, self.current))
        report = shadow.rehearse(self.state, self.current, genre_attested=GENRE)
        self.assertEqual(report["multiArtistBills"], 1)
        self.assertEqual(report["billsWithSomePriorScope"], 1)
        self.assertEqual(report["billsWithAllPriorScope"], 0)
        self.assertEqual(report["performerSlotsWithPriorScope"], 1)
        self.assertEqual(report["freshEventsValidated"], 0)
        self.assertEqual((self.state, self.current), before)


if __name__ == "__main__":
    unittest.main()
