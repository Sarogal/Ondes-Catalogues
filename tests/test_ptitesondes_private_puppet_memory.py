"""Offline persistence contract for independent puppet programme claims."""
from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ptitesondes_private_puppet_memory import reconcile_puppet_memory, PRIVATE_FLAGS
from ptitesondes_private_puppet_sessions import independent_puppet_programme_hint

DAY = date(2027, 1, 2)
SOURCE = "https://theatre-exemple.fr/spectacle"
MUNICIPAL = "https://commune-exemple.fr/agenda"


def report(ref="a" * 64, day=DAY, starts=(("2027-02-10", "15:30"),),
           source=SOURCE, origin="municipal_link"):
    hint = {"title_hint": "Guignol à l’école", "category_hint_only": "spectacle-jeunesse",
            **PRIVATE_FLAGS, "exact_start_claims": [
                {"date": d, "start_local": t} for d, t in starts]}
    review = {"publication_ready": False, "public_writes": 0}
    if origin == "oa_link":
        review["private_oa_url_reviews"] = [{"url": source,
            "private_puppet_programme_hint": hint}]
    else:
        review["private_research_reviews"] = [{"source_url": source,
            "municipal_url": MUNICIPAL, "private_puppet_programme_hint": hint}]
    return {"ref": ref, "day": day.isoformat(), "review": review}


class PuppetMemoryTests(unittest.TestCase):
    def test_parser_hint_replay_and_two_origins(self):
        item = report()
        hint = independent_puppet_programme_hint(
            "<main><h1>Guignol à l’école</h1><p>Tout public dès 3 ans.</p>"
            "<p>Spectacle de marionnettes.</p><h2>Février 2027</h2>"
            "<p>10 à 15h30</p></main>", DAY)
        self.assertIsNotNone(hint)
        item["review"]["private_research_reviews"][0]["private_puppet_programme_hint"] = hint
        batch = [item, report(ref="b" * 64, origin="oa_link")]
        memory, summary = reconcile_puppet_memory(None, batch, DAY)
        self.assertEqual(summary["puppet_start_claims_new"], 1)
        self.assertEqual(summary["puppet_start_observations_new"], 2)
        original = deepcopy(memory)
        again, summary = reconcile_puppet_memory(memory, batch, DAY)
        self.assertEqual(again, original)
        self.assertEqual(memory, original)
        self.assertEqual(summary["puppet_start_observations_new"], 0)
        self.assertNotIn(SOURCE, json.dumps(summary))
        self.assertNotIn("Guignol", json.dumps(summary))

    def test_changed_programme_preserves_individual_starts(self):
        memory, _ = reconcile_puppet_memory(None, [report(starts=(
            ("2027-02-10", "15:30"), ("2027-02-11", "15:30")))], DAY)
        updated, summary = reconcile_puppet_memory(memory, [report(starts=(
            ("2027-02-10", "15:30"), ("2027-02-11", "16:30")))], DAY)
        self.assertEqual(summary["puppet_start_claims_saved"], 3)
        self.assertEqual(summary["puppet_start_claims_new"], 1)
        self.assertEqual(summary["puppet_start_observations_new"], 1)
        self.assertTrue(all(not row["hint"]["publication_ready"]
                            for row in updated["claims"]))
        self.assertFalse(any("end" in row["start"] for row in updated["claims"]))

    def test_later_observations_and_expired_history(self):
        memory, _ = reconcile_puppet_memory(None, [report()], DAY)
        later = date(2027, 1, 3)
        memory, summary = reconcile_puppet_memory(memory, [report(day=later)], later)
        self.assertEqual(summary["puppet_start_observations_new"], 1)
        self.assertEqual(len(memory["claims"][0]["observations"]), 2)
        expired, summary = reconcile_puppet_memory(memory, [], date(2027, 3, 1))
        self.assertEqual(expired, memory)
        self.assertEqual(summary["puppet_start_claims_date_not_expired"], 0)

    def test_distinct_source_identity(self):
        memory, _ = reconcile_puppet_memory(None, [
            report(), report(source=SOURCE + "/autre")], DAY)
        self.assertEqual(len(memory["claims"]), 2)

    def test_invalid_claims_and_forged_flags_fail_closed(self):
        bad = report()
        bad["review"]["private_research_reviews"][0]["private_puppet_programme_hint"]["publication_ready"] = True
        for item in (bad, report(source="https://127.0.0.1/a"),
                     report(starts=(("2027-02-10", "24:00"),)),
                     report(starts=(("2026-12-31", "15:30"),)),
                     report(starts=(("2027-12-31", "15:30"),)),
                     report(starts=(("2027-02-10", "15:30"),) * 2)):
            with self.subTest(item=item), self.assertRaises(ValueError):
                reconcile_puppet_memory(None, [item], DAY)

    def test_invalid_stored_memory_fails_closed(self):
        memory, _ = reconcile_puppet_memory(None, [report()], DAY)
        memory["claims"][0]["id"] = "bad"
        with self.assertRaises(ValueError):
            reconcile_puppet_memory(memory, [], DAY)

    def test_bounded_memory_no_silent_deletion(self):
        memory, _ = reconcile_puppet_memory(None, [report()], DAY)
        original = deepcopy(memory)
        with patch("ptitesondes_private_puppet_memory.MAX_CLAIMS", 1):
            with self.assertRaisesRegex(ValueError, "capacity_requires_partition"):
                reconcile_puppet_memory(memory, [
                    report(starts=(("2027-02-11", "15:30"),))], DAY)
        self.assertEqual(original, memory)
        with patch("ptitesondes_private_puppet_memory.MAX_MEMORY_BYTES", 10):
            with self.assertRaisesRegex(ValueError, "bytes_require_partition"):
                reconcile_puppet_memory(memory, [], DAY)


if __name__ == "__main__":
    unittest.main()
