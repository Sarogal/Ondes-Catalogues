"""Contract tests for cross-application advisory cache, without network."""
import copy
import datetime as dt
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import ondes_acceslibre_advisory_cache as cache

DAY = dt.date(2026, 11, 30)
TARGET = ("Salle Exemple", "Nantes", "44000")
ROW = {"id": "erp-1", "name": TARGET[0], "commune": TARGET[1],
       "postal_code": TARGET[2], "code_insee": "44109", "numero": "10",
       "voie": "rue Exemple", "latitude": "47.2", "longitude": "-1.5",
       "site_internet": "http://example.org/"}


class AdvisoryCacheTests(unittest.TestCase):
    def make(self, rows=None, targets=None):
        return cache.build(targets if targets is not None else [TARGET],
                           iter([ROW] if rows is None else rows), DAY)

    def test_exact_identity_reused_without_authority(self):
        report = self.make([dict(ROW, unneeded="do not retain"), ROW],
                           [TARGET, ("SALLE EXEMPLE", "NANTES", "44000")])
        self.assertEqual(report["targets"], 1)
        self.assertEqual(report["rows_scanned"], 2)
        self.assertFalse(report["publication_ready"])
        self.assertTrue(report["independent_recheck_required"])
        self.assertEqual(report["public_writes"], 0)
        self.assertEqual(cache.lookup(report, *TARGET, DAY), ROW)
        self.assertIsNone(cache.lookup(report, "Salle Exemple annexe", "Nantes", "44000", DAY))
        self.assertIsNone(cache.lookup(report, "Salle Exemple", "Nantes", "44100", DAY))
        self.assertNotIn("unneeded", json.dumps(report))
        result = cache.lookup(report, *TARGET, DAY)
        result["latitude"] = "0"
        self.assertEqual(cache.lookup(report, *TARGET, DAY), ROW)

    def test_competing_or_incomplete_rows_cannot_disappear(self):
        for other in (dict(ROW, id="erp-2"), dict(ROW, latitude=""),
                      dict(ROW, longitude="-1.6"), dict(ROW, id=None),
                      dict(ROW, voie="X" * 1025)):
            for rows in ([ROW, other], [other, ROW]):
                with self.subTest(other=other["id"], order=rows[0]["id"]):
                    report = self.make(rows)
                    self.assertIsNone(cache.lookup(report, *TARGET, DAY))
                    self.assertEqual(next(iter(report["entries"].values()))["status"], "ambiguous")

    def test_stale_future_or_forged_cache_rejected(self):
        report = self.make()
        self.assertEqual(cache.lookup(report, *TARGET, DAY + dt.timedelta(days=7)), ROW)
        self.assertIsNone(cache.lookup(report, *TARGET, DAY + dt.timedelta(days=8)))
        self.assertIsNone(cache.lookup(report, *TARGET, DAY - dt.timedelta(days=1)))
        for changes in ({"publication_ready": True}, {"public_writes": 1},
                        {"public_writes": False}, {"source": "other"},
                        {"independent_recheck_required": False},
                        {"day": "invalid"}):
            self.assertIsNone(cache.lookup(dict(report, **changes), *TARGET, DAY))
        corrupt = copy.deepcopy(report)
        next(iter(corrupt["entries"].values()))["row"]["commune"] = "Rennes"
        self.assertIsNone(cache.lookup(corrupt, *TARGET, DAY))

    def test_invalid_point_and_no_match_are_not_hints(self):
        for rows in ([], [dict(ROW, latitude="nan")],
                     [dict(ROW, latitude="0", longitude="0")],
                     [dict(ROW, code_insee="")], [dict(ROW, commune="Rennes")]):
            self.assertIsNone(cache.lookup(self.make(rows), *TARGET, DAY))
        with self.assertRaises(ValueError):
            self.make(targets=[("Salle", None, "44000")])

    def test_local_cache_load_is_optional_and_bounded(self):
        with TemporaryDirectory() as folder:
            p = Path(folder) / "cache.json"
            self.assertEqual(cache.load(p), {})
            p.write_text(json.dumps(self.make()), encoding="utf-8")
            self.assertEqual(cache.lookup(cache.load(p), *TARGET, DAY), ROW)
            p.write_text("invalid", encoding="utf-8")
            self.assertEqual(cache.load(p), {})
            p.write_bytes(b" " * (cache.MAX_BYTES + 1))
            self.assertEqual(cache.load(p), {})


if __name__ == "__main__":
    unittest.main()
