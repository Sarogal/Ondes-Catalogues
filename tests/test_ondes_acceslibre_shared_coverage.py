"""Offline parity and single-export coverage tests."""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ondes_acceslibre_export import COLUMNS
from ondes_acceslibre_shared_coverage import scan_both
from ptitesondes_acceslibre_geo_hints import scan_file
from test_ptitesondes_acceslibre_geo_hints import DAY, DOC, ROW

CONCERTS = {"schemaVersion": 1, "venues": [
    {"name": ROW["name"], "city": "Nantes", "postalCode": "44100"},
    {"name": "Autre salle", "city": "Nantes", "postalCode": "44100"},
]}


class SharedAcceslibreTests(unittest.TestCase):
    def compare(self, rows, concerts=CONCERTS):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "erp.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=sorted(COLUMNS), delimiter=";")
                writer.writeheader()
                writer.writerows(rows)
            old = scan_file(DOC, DAY, path)
            shared = scan_both(concerts, DOC, DAY, path)
        self.assertEqual(shared["children"], {k: v for k, v in old.items() if k != "hints"})
        self.assertEqual(shared["export_passes"], 1)
        self.assertEqual(shared["concerts"]["rows_scanned"], len(rows))
        self.assertFalse(shared["publication_ready"])
        self.assertEqual(shared["public_writes"], 0)
        return shared["concerts"]

    def test_single_stream_counts_both_catalogues(self):
        report = self.compare([ROW, dict(ROW, id="other-town", commune="Rennes")])
        self.assertEqual(report["unique_identity_hints"], 1)
        self.assertEqual(report["unmatched_venues"], 1)
        self.assertEqual(report["ambiguous_venues"], 0)

    def test_competing_records_remain_ambiguous(self):
        for other in (dict(ROW, id="second", latitude=""),
                      dict(ROW, longitude="-1.58")):
            with self.subTest(other=other):
                report = self.compare([ROW, other])
                self.assertEqual(report["unique_identity_hints"], 0)
                self.assertEqual(report["ambiguous_venues"], 1)
        self.assertEqual(self.compare([ROW, dict(ROW)])["unique_identity_hints"], 1)

    def test_duplicate_catalogue_identity_is_not_unique(self):
        catalogue = {"schemaVersion": 1, "venues": [CONCERTS["venues"][0]] * 2}
        report = self.compare([ROW], concerts=catalogue)
        self.assertEqual(report["unique_identity_hints"], 0)
        self.assertEqual(report["ambiguous_venues"], 2)


if __name__ == "__main__":
    unittest.main()
