"""Shadow replay must not persist a correction, even after an exact match."""
import copy
import datetime as dt
import unittest

import concerts_acceslibre_publisher_shadow as shadow
from test_concerts_acceslibre_live_replay import VENUE, SITE, URL, CENTER

DAY = dt.date(2026, 11, 30)
ORIGINAL = dict(VENUE, latitude=47.1, longitude=-1.4, geoSource="indicative")
CATALOGUE = {"venues": [ORIGINAL], "events": []}
PROPOSAL = {"schema": shadow.contract.evidence.SCHEMA, "venueId": ORIGINAL["id"],
            "eventId": None, "eventDate": None, "officialUrl": URL,
            "officialVenueSourceUrl": URL, "originalVenue": ORIGINAL,
            "venuePatch": {"address": SITE["address"], "postalCode": SITE["postalCode"],
                           "latitude": CENTER[0], "longitude": CENTER[1],
                           "geoSource": "https://www.openstreetmap.org/node/1",
                           "geoPrecision": "named-site-point"},
            "publicationAllowed": False, "publisherAuthorityGranted": False}


class PublisherShadowTests(unittest.TestCase):
    def simulate(self, second):
        original = copy.deepcopy(CATALOGUE)
        data = iter([{"test": (PROPOSAL, "erp-1", "boulevard Ancien")}, second])
        result = shadow.rehearse(CATALOGUE, DAY, ["test"],
            collect=lambda *a: (next(data), {"outcomes": []}))
        self.assertEqual(CATALOGUE, original)
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["publisherAuthorityGranted"])
        self.assertEqual(result["publicWrites"], 0)
        self.assertEqual(result["approvalsPersisted"], 0)
        return result

    def test_exact_independent_replay_passes_in_memory(self):
        result = self.simulate({"test": (copy.deepcopy(PROPOSAL), "erp-1", "boulevard Ancien")})
        self.assertEqual(result["shadow_contract_passes"], 1)

    def test_changed_coordinates_or_directory_identity_reject(self):
        changed = copy.deepcopy(PROPOSAL)
        changed["venuePatch"]["latitude"] += 0.00001
        for second in ({"test": (changed, "erp-1", "boulevard Ancien")},
                       {"test": (PROPOSAL, "erp-2", "boulevard Ancien")}, {}):
            self.assertEqual(self.simulate(second)["shadow_contract_passes"], 0)


if __name__ == "__main__":
    unittest.main()
