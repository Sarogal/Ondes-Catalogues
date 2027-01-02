"""Private handoff fixture tests; no source fetch or catalogue writes."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ptitesondes_datatourisme_family_place_memory import advance, initial_state
from ptitesondes_datatourisme_family_place_discovery import scan, FLAGS
from ptitesondes_datatourisme_place_research_handoff import preview_handoff

DAY = "2027-01-02"


def poi(i=1, **changes):
    return {"uuid": "00000000-0000-4000-8000-%012d" % i,
            "label": {"fr": "Ferme fictive %d" % i},
            "type": ["TeachingFarm"], "isObsolete": False,
            "lastUpdate": "2026-12-28",
            "hasBeenCreatedBy": [{"legalName": "Office fictif"}],
            "isLocatedAt": [{"address": [{"addressLocality": "Les Bois",
                           "postalCode": "01234", "hasAddressCity": {"insee": "01001"}}]}],
            **changes}


def observe(rows, previous=None):
    batch = scan(fetch=lambda n: {"objects": rows, "meta": {
        "page": n, "page_size": 20, "total": len(rows),
        "total_pages": 1 if rows else 0}}, budget=1)
    return advance(previous or initial_state(), batch, DAY)[0]


def public(*rows):
    return {"version": 1, "updated_at": DAY, "places": list(rows)}


def public_place():
    return {"id": "test-existing", "name": "Ferme fictive 1", "kind": "lieu-permanent",
            "category": "musee-enfants", "category_label": "Musée pour enfants",
            "city": "Les Bois", "department": "Ain", "region": "Auvergne-Rhône-Alpes",
            "postal_code": "01234", "address": "1 Rue Exemple, 01234 Les Bois",
            "lat": 46.0, "lng": 5.0, "geo_precision": "lieu", "age_min": None,
            "age_max": None, "admission": "tarifs à vérifier",
            "activities": ["visites"], "reservation_note": "Vérifier",
            "official_url": "https://venue.example.com", "geo_source_url": "https://www.openstreetmap.org/node/1",
            "reviewed_at": DAY, "is_publicly_accessible": True}


class HandoffTests(unittest.TestCase):
    def test_valid_identity_research_shape_and_provenance(self):
        state = observe([poi()])
        before = deepcopy(state)
        result = preview_handoff(state, public())
        record = result["research_input_preview"]["records"][0]
        self.assertEqual(result["research_input_preview"]["schema"], "ptitesondes.place_review.v1")
        self.assertEqual((record["city"], record["venue"]), ("Les Bois", "Ferme fictive 1"))
        self.assertFalse(record["public_eligible"])
        self.assertFalse(record["gps_verified"])
        self.assertFalse(record["official_site_verified"])
        self.assertIsNone(record["observed_at"])
        proof = next(iter(result["source_provenance"].values()))
        self.assertEqual(proof["source_creator_names"], ["Office fictif"])
        self.assertEqual(proof["source_last_update"], "2026-12-28")
        self.assertFalse(result["qualification_enabled"])
        self.assertTrue(all(result[k] == v for k, v in FLAGS.items()))
        self.assertEqual(state, before)

    def test_obsolete_missing_identity_and_attribution_are_held(self):
        rows = [poi(1, isObsolete=True), poi(2, isObsolete=None),
                poi(3, hasBeenCreatedBy=[]), poi(4, isLocatedAt=[])]
        # Unknown flag is represented as an absent property by the reader.
        del rows[1]["isObsolete"]
        result = preview_handoff(observe(rows), public())
        self.assertEqual(result["research_input_preview"]["records"], [])
        self.assertEqual(result["summary"]["held"], {
            "source_obsolete": 1, "source_obsolescence_unknown": 1,
            "source_attribution_missing": 1, "source_identity_incomplete": 1})

    def test_duplicate_normalized_source_identities_are_held(self):
        rows = [poi(1), poi(2, label={"fr": "Férme fictive 1"})]
        result = preview_handoff(observe(rows), public())
        self.assertEqual(result["summary"]["private_research_candidates"], 0)
        self.assertEqual(result["summary"]["held"]["multiple_source_ids_for_identity"], 2)

    def test_duplicate_public_identity_prevents_research(self):
        result = preview_handoff(observe([poi()]), public(public_place()))
        self.assertEqual(result["summary"]["held"]["already_public_identity"], 1)
        self.assertEqual(result["summary"]["private_research_candidates"], 0)

    def test_identity_change_not_silently_overwritten(self):
        state = observe([poi()])
        state = observe([poi(label={"fr": "Nouvelle ferme"})], state)
        result = preview_handoff(state, public())
        self.assertEqual(result["summary"]["held"]["source_identity_changed_requires_review"], 1)

    def test_corrupt_state_and_public_catalogue_fail_closed(self):
        with self.assertRaises(ValueError):
            preview_handoff({}, public())
        with self.assertRaises(ValueError):
            preview_handoff(observe([poi()]), {})


if __name__ == "__main__":
    unittest.main()
