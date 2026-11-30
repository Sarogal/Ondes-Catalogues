"""Shared producer parity, one pass, and conservative identity admission."""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import ondes_acceslibre_advisory_cache as cache
from ondes_acceslibre_cache_preview import produce
from ondes_acceslibre_export import COLUMNS
from test_ptitesondes_acceslibre_geo_hints import DAY, DOC, ROW

CONCERTS = {"schemaVersion": 1, "venues": [
    {"name": ROW["name"], "city": "Nantes", "postalCode": "44100"},
    {"name": "Autre salle", "city": "Nantes", "postalCode": "44100"},
]}


class SharedCachePreviewTests(unittest.TestCase):
    def run_preview(self, rows, concerts=CONCERTS, children=DOC):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "erp.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=sorted(COLUMNS), delimiter=";")
                writer.writeheader()
                writer.writerows(rows)
            snapshot, summary = produce(concerts, children, DAY, path)
        self.assertEqual(summary["export_passes"], 1)
        self.assertEqual(summary["national_rows_scanned"], len(rows))
        self.assertEqual(snapshot["national_rows_scanned"], len(rows))
        self.assertFalse(summary["publication_ready"])
        self.assertFalse(snapshot["publication_ready"])
        self.assertEqual(summary["public_writes"], 0)
        return snapshot, summary

    def test_one_shared_identity_without_inventing_children_postcode(self):
        snapshot, summary = self.run_preview([ROW, dict(ROW, commune="Rennes")])
        self.assertEqual(summary["concert_targets"], 2)
        self.assertEqual(summary["children_accepted_targets"], 1)
        self.assertEqual(summary["shared_targets"], 1)
        self.assertEqual(summary["concert_cache_hits"], 1)
        self.assertEqual(summary["children_cache_hits"], 1)
        self.assertEqual(cache.lookup(snapshot, ROW["name"], "Nantes", "44100", DAY), ROW)

    def test_conflicting_rows_never_turn_into_cached_identity(self):
        for other in (dict(ROW, id="second", latitude=""),
                      dict(ROW, latitude="47.3")):
            snapshot, summary = self.run_preview([ROW, other])
            self.assertEqual(summary["children_accepted_targets"], 0)
            self.assertEqual(summary["concert_cache_hits"], 0)
            self.assertIsNone(cache.lookup(snapshot, ROW["name"], "Nantes", "44100", DAY))

    def test_duplicate_catalogue_identity_not_counted_as_concert_target(self):
        concerts = {"schemaVersion": 1, "venues": [CONCERTS["venues"][0]] * 2}
        _, summary = self.run_preview([ROW], concerts=concerts)
        self.assertEqual(summary["concert_targets"], 0)
        self.assertEqual(summary["concert_ambiguous_catalogue_identities"], 2)
        self.assertEqual(summary["children_cache_hits"], 1)


if __name__ == "__main__":
    unittest.main()
