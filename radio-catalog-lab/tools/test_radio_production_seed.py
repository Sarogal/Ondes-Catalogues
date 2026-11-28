import copy
import unittest
from unittest.mock import patch
from pathlib import Path

from radio_production_seed import prepare
from radio_daily_baseline_verify import strict_json
from radio_production_artwork_audit import PRODUCTION_BASE
from radio_artwork_negative_evidence import REJECTED_DIGESTS
from test_radio_catalog_guard import catalog, station

BAD = next(iter(REJECTED_DIGESTS))
GOOD = "a" * 64
SOURCE = "b" * 64
DAY = "2026-11-28T00:00:00Z"


def descriptor(sha):
    return {"asset_id":"sha256:"+sha, "sha256":sha, "revision":1,
            "url":"https://radio.example.org/logo.png", "byte_size":1000,
            "width":128, "height":128, "mime_type":"image/png"}


class ProductionSeedTests(unittest.TestCase):
    def fixture(self):
        a = station()
        a["logo"] = descriptor(GOOD)
        b = station("go-station-000002", "legacy-uuid-002")
        b["logo"] = descriptor(BAD)
        c = station("go-station-000003", "legacy-uuid-003")
        return catalog(a,b,c,sequence=9)

    def run_seed(self, doc, *, ambiguous=False, timestamp=DAY):
        audit = {"references":[{"station_id":"go-station-000001",
                                "production_url":PRODUCTION_BASE+GOOD+".png"}],
                 "rejected_references":[{"station_id":"go-station-000001" if ambiguous else "go-station-000002"}],
                 "eligible_distinct_count":1}
        with patch("radio_production_seed.validate_shape"), patch("radio_production_seed.qualify", return_value=audit):
            return prepare(doc, Path("."), source_sha=SOURCE, timestamp=timestamp)

    def test_exact_delta_preserves_all_station_and_stream_data(self):
        doc = self.fixture()
        old = copy.deepcopy(doc)
        raw, report = self.run_seed(doc)
        result = strict_json(raw)
        expected = copy.deepcopy(old)
        expected.update(release_sequence=10, generated_at=DAY)
        expected["stations"][0]["logo"]["url"] = PRODUCTION_BASE+GOOD+".png"
        expected["stations"][1]["logo"] = None
        self.assertEqual(result, expected)
        self.assertEqual(doc, old)
        self.assertEqual(report["removed_logo_station_ids"], ["go-station-000002"])
        self.assertFalse(report["signed"])
        self.assertFalse(report["publication_allowed"])
        self.assertTrue(report["rights_review_required"])
        self.assertEqual(report["original_sources"][0]["prior_url"], old["stations"][0]["logo"]["url"])

    def test_suspicion_alone_does_not_delete_a_logo(self):
        with self.assertRaisesRegex(ValueError, "ambiguous artwork"):
            self.run_seed(self.fixture(), ambiguous=True)

    def test_reject_backdated_seed(self):
        with self.assertRaisesRegex(ValueError, "timestamp"):
            self.run_seed(self.fixture(), timestamp="2026-01-01T00:00:00Z")

    def test_deterministic_bytes(self):
        doc = self.fixture()
        self.assertEqual(self.run_seed(doc), self.run_seed(doc))


if __name__ == "__main__":
    unittest.main()
