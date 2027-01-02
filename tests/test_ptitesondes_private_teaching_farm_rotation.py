"""Synthetic source calls only; no live collection."""
from copy import deepcopy
from datetime import date
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from test_ptitesondes_datatourisme_place_research_handoff import observe, poi, public
from ptitesondes_private_teaching_farm_rotation import research_batch
from ptitesondes_datatourisme_family_place_discovery import FLAGS

DAY = date(2027, 1, 2)
URL = "https://farm.example/visites"


class FarmRotationTests(unittest.TestCase):
    def setUp(self):
        self.memory = observe([poi(i) for i in range(1, 5)])
        self.calls = []
        self.name = None

    def osm(self, city, name):
        self.calls.append(("osm", name))
        self.name = name
        return {"elements": [{"type": "node", "id": 123, "lat": 46.0, "lon": 5.0,
                    "tags": {"name": name, "tourism": "attraction", "addr:city": city,
                             "addr:postcode": "01234", "addr:street": "Rue des Prés",
                             "website": URL}}]}

    def page(self, url):
        self.calls.append(("page", url))
        return (f"<main><h1>{self.name}</h1><p>Rue des Prés, 01234 Les Bois</p>"
                "<p>Notre ferme pédagogique accueille les familles toute l’année.</p>"
                "<p>Découverte des animaux et visite de la ferme.</p></main>")

    def admin(self, lat, lng):
        self.calls.append(("admin", lat, lng))
        return [{"nom": "Les Bois", "code": "01001", "codesPostaux": ["01234"],
                 "departement": {"nom": "Ain", "code": "01"},
                 "region": {"nom": "Auvergne-Rhône-Alpes", "code": "84"},
                 "codeDepartement": "01", "codeRegion": "84"}]

    def batch(self, previous=None, **kw):
        options = dict(osm_fetch=self.osm, page_read=self.page, admin_fetch=self.admin)
        options.update(kw)
        return research_batch(self.memory, public(), previous, DAY, **options)

    def test_batch_qualifies_and_preserves_flags_and_provenance(self):
        memory = deepcopy(self.memory)
        cursor, report = self.batch(limit=2)
        self.assertEqual(len(self.calls), 6)
        self.assertEqual(cursor["sequence"], 2)
        self.assertEqual(report["summary"]["statuses"], {"private_evidence_found": 2})
        for row in report["results"]:
            self.assertTrue(row["source_provenance"]["source_uuid"])
            for name, value in FLAGS.items():
                self.assertEqual(row[name], value)
                self.assertEqual(row["evidence"][name], value)
        self.assertEqual(self.memory, memory)

    def test_resume_and_fair_mix(self):
        cursor, report = self.batch(limit=2)
        before = deepcopy(cursor)
        cursor2, report2 = self.batch(cursor, limit=2)
        used = {r["venue"] for r in report["results"]}
        next_used = {r["venue"] for r in report2["results"]}
        self.assertEqual(len(used & next_used), 1)
        self.assertEqual(cursor2["sequence"], 4)
        self.assertEqual(cursor, before)

    def test_single_candidate_does_not_starve_fresh(self):
        cursor, r = self.batch(limit=1)
        cursor, r2 = self.batch(cursor, limit=1)
        self.assertNotEqual(r["results"][0]["venue"], r2["results"][0]["venue"])

    def test_provider_outage_breaker(self):
        def broken(*args):
            raise OSError("offline")
        cursor, report = self.batch(limit=4, osm_fetch=broken)
        self.assertEqual(cursor["sequence"], 2)
        self.assertEqual(report["summary"]["stop_reason"], "provider_outage")

    def test_time_budget_without_attempt(self):
        tick = iter([0, 181])
        cursor, report = self.batch(clock=lambda: next(tick))
        self.assertEqual(cursor["sequence"], 0)
        self.assertEqual(report["summary"]["stop_reason"], "time_budget")
        self.assertEqual(self.calls, [])

    def test_postcode_conflict_stops_before_page(self):
        def conflict(city, name):
            response = self.osm(city, name)
            response["elements"][0]["tags"]["addr:postcode"] = "99999"
            return response
        _, report = self.batch(limit=1, osm_fetch=conflict)
        self.assertEqual(report["summary"]["statuses"], {"postal_evidence_conflict": 1})
        self.assertEqual(len(self.calls), 1)

    def test_admin_mismatch_never_qualifies(self):
        def wrong(lat, lng):
            response = self.admin(lat, lng)
            response[0]["code"] = "99999"
            return response
        _, report = self.batch(limit=1, admin_fetch=wrong)
        self.assertIsNone(report["results"][0]["evidence"])

    def test_conflicting_hosts_not_fetched(self):
        def conflict(city, name):
            response = self.osm(city, name)
            response["elements"][0]["tags"]["contact:website"] = "https://other.example/visites"
            return response
        _, report = self.batch(limit=1, osm_fetch=conflict)
        self.assertEqual(report["summary"]["statuses"], {"map_website_missing_or_conflicting": 1})
        self.assertEqual(len(self.calls), 1)

    def test_source_revision_invalidates_previous_attempt(self):
        self.memory = observe([poi()])
        cursor, _ = self.batch(limit=1)
        self.memory = observe([poi(lastUpdate="2027-01-02")], self.memory)
        cursor2, report = self.batch(cursor, limit=1)
        self.assertEqual(len(cursor2["attempts"]), 1)
        self.assertTrue(set(cursor["attempts"]).isdisjoint(cursor2["attempts"]))
        self.assertEqual(report["results"][0]["source_provenance"]["source_last_update"],
                         "2027-01-02")

    def test_obsolete_source_is_never_fetched(self):
        self.memory = observe([poi(isObsolete=True)])
        cursor, report = self.batch()
        self.assertEqual(cursor["sequence"], 0)
        self.assertEqual(report["results"], [])
        self.assertEqual(self.calls, [])

    def test_invalid_inputs_before_providers(self):
        for kwargs in ({"limit": 7}, {"time_budget": 301}, {"previous": {}}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.batch(**kwargs)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
