"""Reproduce the missing-postcode path with synthetic national data."""
import csv
import datetime as dt
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import concerts_acceslibre_live_replay as live
from ondes_acceslibre_export import COLUMNS

DAY = dt.date(2026, 11, 30)
SITE = {"id": "test", "name": "Salle Exemple", "city": "Nantes",
        "address": "120 boulevard des Artistes", "postalCode": "44000",
        "region": "Pays de la Loire", "geoPrecision": "centre de commune"}
VENUE = dict(SITE, address="Adresse exacte à vérifier", postalCode="À vérifier")
URL = "https://salle.example.org/"
CENTER = (47.2, -1.5)
TAGS = {"name": SITE["name"], "addr:city": SITE["city"],
        "addr:postcode": SITE["postalCode"], "addr:housenumber": "120",
        "addr:street": "boulevard Ancien", "website": URL}
ROW = {"id": "erp-1", "name": SITE["name"], "commune": SITE["city"],
       "postal_code": SITE["postalCode"], "code_insee": "44109", "numero": "120",
       "voie": "boulevard des Artistes", "site_internet": URL,
       "latitude": "47.2", "longitude": "-1.5"}


def held(source, venue, *, street_conflict_observer):
    street_conflict_observer(SITE, TAGS, CENTER, CENTER, URL,
                             ("https://www.openstreetmap.org/node/1", *CENTER, "named-site-point"))
    raise live.evidence.StandaloneGeoHeld(
        "registered_geo", live.evidence.geo.NamedFeatureHeld("osm_street_conflict"))


class LiveReplayTests(unittest.TestCase):
    def collect(self, verify=held, source=URL, venue=VENUE):
        return live.capture({"venues": [venue]}, requested=["test"],
                            source_for=lambda v: source, verify=verify)

    def evaluate(self, report, observations, rows):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "erp.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=sorted(COLUMNS), delimiter=";")
                writer.writeheader()
                writer.writerows(rows)
            return live.evaluate(report, observations, DAY, path)

    def test_missing_postcode_does_not_exclude_registered_source(self):
        report, observations = self.collect()
        self.assertEqual(len(observations), 1)
        self.assertEqual(VENUE["postalCode"], "À vérifier")
        self.assertEqual(report["outcomes"][0]["detail"], "osm_street_conflict")
        result = self.evaluate(report, observations, [ROW])
        self.assertEqual(result["corroboration_by_venue"],
                         {"test": "corroborated_street_conflict"})
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["publisherAuthorityGranted"])
        self.assertEqual(result["approvalsProposed"], 0)

    def test_competing_directory_rows_remain_held(self):
        report, observations = self.collect()
        result = self.evaluate(report, observations,
                               [ROW, dict(ROW, id="other", latitude="")])
        self.assertEqual(result["corroboration_by_venue"],
                         {"test": "no_unique_fresh_directory_hint"})

    def test_no_download_without_observed_exact_conflict(self):
        def normal(source, venue, *, street_conflict_observer):
            return {}
        for verify, source in ((normal, URL), (held, None)):
            report, observations = self.collect(verify, source)
            self.assertEqual(observations, [])
            self.assertEqual(live.evaluate(report, observations, DAY)["export_passes"], 0)

    def test_unrelated_observation_is_not_accepted(self):
        def unrelated(source, venue, *, street_conflict_observer):
            street_conflict_observer(dict(SITE, name="Autre salle"),
                                     TAGS, CENTER, CENTER, URL,
                                     ("https://www.openstreetmap.org/node/1", *CENTER, "named-site-point"))
            raise live.evidence.StandaloneGeoHeld(
                "registered_geo", live.evidence.geo.NamedFeatureHeld("osm_street_conflict"))
        _, observations = self.collect(unrelated)
        self.assertEqual(observations, [])


if __name__ == "__main__":
    unittest.main()
