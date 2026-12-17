"""Offline guards for the cross-decade count-only report."""
import json
import unittest
from unittest.mock import patch

from scripts import music_hellfest_review_cross_decades as compare
from scripts import music_hellfest_archive_review_2010s as pinned


def row(start, end, names):
    return {"slug": "hellfest", "startDate": start, "endDate": end,
            "source": pinned.SOURCE, "coverage": "partial",
            "performanceVerified": False, "lineup": names}


def later():
    return {"schema": "grossesondes.music.historical-batch-review.v1",
            "source": pinned.SOURCE, "sourceSha256": pinned.HTML_SHA256,
            "excludedTables": list(pinned.EXCLUDED), "requiresEditorialReview": True,
            "publicationAllowed": False, "approvalsProposed": 0,
            "editions": [row("2010-06-18", "2010-06-20", ["Example A", "Example B"])]}


class CrossDecadeTests(unittest.TestCase):
    def test_overlap_count_not_identity(self):
        with patch.object(compare, "nominations", return_value=[
                {"lineup": ["example a", "Example C"]}]), \
                patch.object(pinned.probe, "EDITIONS_2010S", (("2010-06-18", "2010-06-20"),)):
            result = compare.compare({}, later())
        self.assertEqual(result["nominalOverlap"], 1)
        self.assertEqual(result["laterAbsentFromEarlier"], 1)
        self.assertEqual(result["combinedDistinctNames"], 3)
        self.assertFalse(result["publicationAllowed"])
        self.assertTrue(result["laterRequiresEditorialReview"])
        self.assertNotIn("Example", json.dumps(result))

    def test_mismatch_and_authority_rejected(self):
        with patch.object(compare, "nominations", return_value=[]):
            for changes in ({"sourceSha256": "wrong"}, {"excludedTables": []},
                            {"publicationAllowed": True}, {"editions": []}):
                with self.assertRaises(ValueError):
                    compare.compare({}, later() | changes)

    def test_earlier_artifact_not_bypassed(self):
        with self.assertRaises(ValueError):
            compare.compare({}, later())
