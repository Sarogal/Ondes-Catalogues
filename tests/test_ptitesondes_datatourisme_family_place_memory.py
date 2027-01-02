"""Private source memory tests, using only synthetic provider responses."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ptitesondes_datatourisme_family_place_memory as memory
from ptitesondes_datatourisme_family_place_discovery import FLAGS, scan

DAY = "2027-01-02"


def poi(i=1, **changes):
    return {"uuid": "00000000-0000-4000-8000-%012d" % i,
            "label": {"fr": "Ferme fictive %d" % i},
            "type": ["TeachingFarm"], "isObsolete": False,
            "lastUpdate": "2026-12-28",
            "hasBeenCreatedBy": [{"legalName": "Office fictif"}],
            "isLocatedAt": [{"address": [{"addressLocality": "Les Bois",
                           "postalCode": "01234", "hasAddressCity": {"insee": "01001"}}]}],
            **changes}


def page(n, total=1, modify=None):
    rows = [poi(i + 1) for i in range((n - 1) * 20, min(n * 20, total))]
    if modify:
        rows[0] = modify(rows[0])
    return {"objects": rows, "meta": {"page": n, "page_size": 20,
                    "total": total, "total_pages": (total + 19) // 20}}


def batch(total=1, modify=None):
    return scan(fetch=lambda n: page(n, total, modify), budget=1)


class TeachingFarmMemoryTests(unittest.TestCase):
    def test_paginated_memory_keeps_earlier_page(self):
        state = memory.initial_state()
        state, summary = memory.advance(state, batch(21), DAY)
        self.assertEqual(summary["new_identities"], 20)
        self.assertEqual(state["next_page"], 2)
        two = scan(2, fetch=lambda n: page(n, 21), budget=1)
        state, summary = memory.advance(state, two, DAY)
        self.assertEqual(summary["new_identities"], 1)
        self.assertEqual(len(state["records"]), 21)
        self.assertEqual(state["next_page"], 1)
        self.assertTrue(all(state[k] == v for k, v in FLAGS.items()))

    def test_repeated_discovery_not_duplicate(self):
        original = memory.initial_state()
        state, a = memory.advance(original, batch(), DAY)
        later, b = memory.advance(state, batch(), "2027-01-03")
        self.assertEqual(a["new_identities"], 1)
        self.assertEqual(b["new_identities"], 0)
        self.assertEqual(b["new_versions"], 0)
        self.assertEqual(original, memory.initial_state())
        entry = next(iter(later["records"].values()))
        self.assertEqual(entry["first_seen"], DAY)
        self.assertEqual(entry["last_seen"], "2027-01-03")
        self.assertEqual(len(entry["versions"]), 1)

    def test_obsolete_and_conflicting_updates_are_not_overwritten(self):
        state, _ = memory.advance(memory.initial_state(), batch(), DAY)
        def changed(row):
            return {**row, "isObsolete": True, "label": {"fr": "Ancienne ferme fictive"}}
        state, summary = memory.advance(state, batch(modify=changed), DAY)
        entry = next(iter(state["records"].values()))
        self.assertEqual(len(entry["versions"]), 2)
        self.assertEqual(summary["explicit_obsolete_latest"], 1)
        self.assertFalse(entry["versions"][entry["latest_fingerprint"]]["record"]["publication_ready"])
        state, summary = memory.advance(state, batch(), "2027-01-03")
        entry = next(iter(state["records"].values()))
        self.assertEqual(len(entry["versions"]), 2)
        self.assertEqual(summary["explicit_obsolete_latest"], 0)
        self.assertTrue(any(v["record"]["source_obsolete"] for v in entry["versions"].values()))

    def test_missing_source_identity_does_not_delete_history(self):
        state, _ = memory.advance(memory.initial_state(), batch(), DAY)
        new, summary = memory.advance(state, batch(0), "2027-01-03")
        self.assertEqual(len(new["records"]), 1)
        self.assertEqual(summary["rows_examined"], 0)
        self.assertEqual(new["records"], state["records"])

    def test_bad_cursor_and_tampered_flags_rejected(self):
        state, _ = memory.advance(memory.initial_state(), batch(21), DAY)
        with self.assertRaises(ValueError):
            memory.advance(state, batch(21), DAY)
        bad = scan(2, fetch=lambda n: page(n, 21), budget=1)
        bad["records"][0]["public_eligible"] = True
        with self.assertRaises(ValueError):
            memory.advance(state, bad, DAY)
        bad = scan(2, fetch=lambda n: page(n, 21), budget=1)
        bad["pages_examined"] = 2
        with self.assertRaises(ValueError):
            memory.advance(state, bad, DAY)

    def test_invalid_prior_fingerprint_and_permissions_rejected(self):
        state, _ = memory.advance(memory.initial_state(), batch(), DAY)
        bad = deepcopy(state)
        entry = next(iter(bad["records"].values()))
        entry["versions"][entry["latest_fingerprint"]]["record"]["name_hint"] = "Changed"
        with self.assertRaises(ValueError):
            memory.validate_state(bad)
        bad = deepcopy(state)
        bad["public_writes"] = False
        with self.assertRaises(ValueError):
            memory.validate_state(bad)

    def test_shrink_recovery_keeps_historical_records_and_restarts(self):
        state, _ = memory.advance(memory.initial_state(), batch(70), DAY)
        self.assertEqual(state["next_page"], 2)
        recovery = scan(2, fetch=lambda n: page(n, 3), budget=2)
        new, summary = memory.advance(state, recovery, "2027-01-03")
        self.assertEqual(len(new["records"]), 20)
        self.assertEqual(new["next_page"], 1)
        self.assertTrue(summary["recovered_from_shrink"])
        self.assertEqual(summary["requests_used"], 2)
        forged = deepcopy(recovery)
        forged["total"] = 50
        with self.assertRaises(ValueError):
            memory.advance(state, forged, DAY)
        forged = deepcopy(recovery)
        forged["requests_used"] = 1
        with self.assertRaises(ValueError):
            memory.advance(state, forged, DAY)

    def test_capacity_fails_closed(self):
        state, _ = memory.advance(memory.initial_state(), batch(), DAY)
        def changed(row):
            return {**row, "isObsolete": True}
        with patch.object(memory, "MAX_VERSIONS_PER_IDENTITY", 1):
            with self.assertRaises(ValueError):
                memory.advance(state, batch(modify=changed), DAY)
        with patch.object(memory, "MAX_IDENTITIES", 1):
            with self.assertRaises(ValueError):
                memory.advance(state, batch(2), DAY)
        self.assertEqual(len(next(iter(state["records"].values()))["versions"]), 1)

    def test_atomic_file_and_cursor_preserve_on_network_and_write_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private-state.json"
            memory.run_private_cycle(path, path, DAY, fetch=lambda n: page(n, 21), budget=1)
            raw = path.read_bytes()
            self.assertEqual(json.loads(raw)["next_page"], 2)
            def failed(n):
                raise OSError("network")
            with self.assertRaises(OSError):
                memory.run_private_cycle(path, path, DAY, fetch=failed, budget=1)
            self.assertEqual(path.read_bytes(), raw)
            with patch.object(memory.os, "replace", side_effect=OSError("disk")):
                with self.assertRaises(OSError):
                    memory.run_private_cycle(path, path, DAY, fetch=lambda n: page(n, 21), budget=1)
            self.assertEqual(path.read_bytes(), raw)
            self.assertEqual(list(Path(directory).iterdir()), [path])
            memory.run_private_cycle(path, path, DAY, fetch=lambda n: page(n, 21), budget=1)
            self.assertEqual(memory.read_state(path)["next_page"], 1)

    def test_corrupt_state_and_clock_stop_before_provider(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            path.write_text("{}")
            def forbidden(n):
                self.fail("source must not be queried")
            with self.assertRaises(ValueError):
                memory.run_private_cycle(path, path, DAY, fetch=forbidden)
            state, _ = memory.advance(memory.initial_state(), batch(), DAY)
            memory.write_state(path, state)
            with self.assertRaises(ValueError):
                memory.run_private_cycle(path, path, "2027-01-01", fetch=forbidden)

    def test_distinct_previous_and_output_leave_previous_untouched(self):
        with tempfile.TemporaryDirectory() as directory:
            previous = Path(directory) / "previous.json"
            output = Path(directory) / "output.json"
            memory.run_private_cycle(previous, output, DAY, fetch=lambda n: page(n))
            self.assertFalse(previous.exists())
            self.assertEqual(len(memory.read_state(output)["records"]), 1)

    def test_byte_capacity_does_not_replace_state(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            state, _ = memory.advance(memory.initial_state(), batch(), DAY)
            memory.write_state(path, state)
            raw = path.read_bytes()
            with patch.object(memory, "MAX_STATE_BYTES", 10):
                with self.assertRaises(ValueError):
                    memory.write_state(path, state)
            self.assertEqual(path.read_bytes(), raw)


if __name__ == "__main__":
    unittest.main()
