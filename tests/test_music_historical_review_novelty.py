"""Synthetic-only tests; no private data and no network."""
import copy
import json
import unittest

from automation.concerts.festival_music_encyclopedia import SCHEMA, stable_name_key
from scripts.music_historical_review_novelty import compare

SOURCE = "https://fr.wikipedia.org/w/index.php?oldid=241631329"


def edition(start, end, names):
    return {"slug": "hellfest", "startDate": start, "endDate": end,
            "source": SOURCE, "coverage": "partial", "performanceVerified": False,
            "lineup": names}


def review():
    return {"schema": "grossesondes.music.historical-batch-review.v1",
            "source": SOURCE, "sourceSha256": "a" * 64,
            "requiresEditorialReview": True, "publicationAllowed": False,
            "approvalsProposed": 0, "editions": [
                edition("2006-06-23", "2006-06-25", ["Example A", "Example B"]),
                edition("2007-06-22", "2007-06-24", ["EXAMPLE A", "Example C"]),
            ]}


def memory():
    rows = {}
    for label, archived in [("example a", False), ("Example B", True)]:
        key = stable_name_key(label)
        rows[key] = {"festivalNameId": key, "observedNames": [label],
                     "archived": archived, "publicationAllowed": False}
    return {"schema": SCHEMA, "publicationAllowed": False,
            "approvalsProposed": 0, "festivalNames": rows}


class HistoricalNoveltyTests(unittest.TestCase):
    def test_exact_nominal_counts_and_global_dedup(self):
        r, m = review(), memory()
        before = copy.deepcopy((r, m))
        result = compare(r, m)
        self.assertEqual(result["global"], {"distinctNames": 3,
                         "currentNameMatch": 1, "historicalNameMatch": 1,
                         "absentFromFestivalMemory": 1})
        self.assertEqual(result["editions"][1]["absentFromFestivalMemory"], 1)
        self.assertEqual(result["editions"][1]["currentNameMatch"], 1)
        self.assertEqual((r, m), before)
        self.assertFalse(result["identityAuthenticated"])
        self.assertFalse(result["publicationAllowed"])
        self.assertNotIn("Example", json.dumps(result))
        self.assertNotIn(stable_name_key("Example A"), json.dumps(result))

    def test_both_review_schemas(self):
        r = review()
        r["schema"] = "grossesondes.music.licensed-historical-review.v1"
        self.assertEqual(compare(r, memory())["global"]["distinctNames"], 3)

    def test_authority_and_provenance_rejected(self):
        for changes in ({"publicationAllowed": True}, {"approvalsProposed": 1},
                        {"requiresEditorialReview": False}, {"sourceSha256": "x"},
                        {"source": "https://example.com"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                compare(review() | changes, memory())
        with self.assertRaises(ValueError):
            compare(review(), memory() | {"publicationAllowed": True})

    def test_duplicate_edition_or_name_rejected(self):
        r = review()
        r["editions"].append(copy.deepcopy(r["editions"][0]))
        with self.assertRaises(ValueError):
            compare(r, memory())
        r = review()
        r["editions"][0]["lineup"].append("EXAMPLE A")
        with self.assertRaises(ValueError):
            compare(r, memory())

    def test_invalid_memory_row_not_treated_as_absent(self):
        m = memory()
        m["festivalNames"][stable_name_key("Example A")]["observedNames"] = ["Other"]
        with self.assertRaises(ValueError):
            compare(review(), m)
