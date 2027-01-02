"""Offline durable period-memory contract."""
from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ptitesondes_immersive_period_memory import reconcile_period_memory, FLAGS

DAY = date(2027, 1, 2)
SOURCE = "https://organisateur-exemple.fr/parcours"
MUNICIPAL = "https://commune-exemple.fr/agenda"


def report(ref="a" * 64, day=DAY, end="2027-01-24", source=SOURCE,
           origin="municipal_link", title="Parcours lumineux"):
    hint = {"title_hint": title, "category_hint_only": "parcours-immersif",
            "date_start_claim": "2026-11-14", "date_end_claim": end, **FLAGS}
    review = {"publication_ready": False, "public_writes": 0}
    if origin == "oa_link":
        review["private_oa_url_reviews"] = [{"url": source,
                                            "private_immersive_period_hint": hint}]
    else:
        review["private_research_reviews"] = [{"source_url": source,
            "municipal_url": MUNICIPAL, "private_immersive_period_hint": hint}]
    return {"ref": ref, "day": day.isoformat(), "review": review}


class PeriodMemoryTests(unittest.TestCase):
    def test_replay_deduplicates_and_does_not_mutate_input(self):
        batch = [report()]
        memory, summary = reconcile_period_memory(None, batch, DAY)
        self.assertEqual(summary["immersive_period_claims_new"], 1)
        original = deepcopy(memory)
        again, summary = reconcile_period_memory(memory, batch, DAY)
        self.assertEqual(original, memory)
        self.assertEqual(again, memory)
        self.assertEqual(summary["immersive_period_observations_new"], 0)

    def test_two_origins_same_period_one_candidate_two_provenances(self):
        memory, summary = reconcile_period_memory(None, [
            report(), report(ref="b" * 64, origin="oa_link")], DAY)
        self.assertEqual(summary["immersive_period_claims_saved"], 1)
        self.assertEqual(len(memory["periods"][0]["observations"]), 2)
        self.assertNotIn(SOURCE, json.dumps(summary))
        self.assertNotIn(MUNICIPAL, json.dumps(summary))

    def test_changed_period_is_preserved_as_alternative_not_overwrite(self):
        memory, _ = reconcile_period_memory(None, [report()], DAY)
        updated, summary = reconcile_period_memory(memory, [
            report(end="2027-02-01")], DAY)
        self.assertEqual(summary["immersive_period_claims_new"], 1)
        self.assertEqual({row["hint"]["date_end_claim"]
                          for row in updated["periods"]},
                         {"2027-01-24", "2027-02-01"})
        self.assertTrue(all(not row["hint"]["publication_ready"]
                            for row in updated["periods"]))

    def test_new_day_and_expired_history_are_retained(self):
        memory, _ = reconcile_period_memory(None, [report()], DAY)
        future = date(2027, 1, 3)
        newer, _ = reconcile_period_memory(memory, [report(day=future)], future)
        self.assertEqual(len(newer["periods"][0]["observations"]), 2)
        expired, summary = reconcile_period_memory(newer, [], date(2027, 2, 1))
        self.assertEqual(expired, newer)
        self.assertEqual(summary["immersive_period_claims_not_expired"], 0)

    def test_source_and_edition_identity_not_collapsed_by_title(self):
        memory, _ = reconcile_period_memory(None, [
            report(), report(source=SOURCE + "/autre-edition")], DAY)
        self.assertEqual(len(memory["periods"]), 2)

    def test_forged_approval_or_bad_url_fails_closed(self):
        bad = report()
        bad["review"]["private_research_reviews"][0]["private_immersive_period_hint"]["publication_ready"] = True
        for item in (bad, report(source="http://example.fr/a"),
                     report(source="https://127.0.0.1/a"), report(ref="../file")):
            with self.assertRaises(ValueError):
                reconcile_period_memory(None, [item], DAY)

    def test_memory_limit_preserves_input_and_does_not_drop_history(self):
        memory, _ = reconcile_period_memory(None, [report()], DAY)
        old = deepcopy(memory)
        with patch("ptitesondes_immersive_period_memory.MAX_PERIODS", 1):
            with self.assertRaisesRegex(ValueError, "capacity_requires_partition"):
                reconcile_period_memory(memory, [report(end="2027-02-01")], DAY)
        self.assertEqual(memory, old)

    def test_byte_capacity_fails_closed(self):
        with patch("ptitesondes_immersive_period_memory.MAX_MEMORY_BYTES", 10):
            with self.assertRaisesRegex(ValueError, "bytes_require_partition"):
                reconcile_period_memory(None, [report()], DAY)

if __name__ == "__main__":
    unittest.main()
