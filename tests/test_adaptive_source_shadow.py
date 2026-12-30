import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from automation.common import adaptive_source_shadow as shadow

DAY = dt.date(2026, 12, 30)
NOW = "2026-12-30T12:00:00+00:00"


def obs(source, **kw):
    return shadow.observation(source, "m", NOW, "read", **kw)


def meta(group="A", mandatory=False):
    return {"method": "m", "group": group, "mandatory": mandatory}


class ShadowTests(unittest.TestCase):
    def test_exact_replay_and_conflicting_replay(self):
        row = obs("s", raw_leads=50)
        first = shadow.merge(None, [row], DAY)
        self.assertEqual(first, shadow.merge(first, [row], DAY))
        with self.assertRaises(ValueError):
            shadow.merge(first, [obs("s", raw_leads=51)], DAY)
        self.assertEqual(first["rows"], [row])

    def test_no_novelty_is_not_failure_or_unknown(self):
        rows = [obs("a", raw_leads=0), obs("b"),
                shadow.observation("c", "m", NOW, "error")]
        stats = shadow.ranking(shadow.merge(None, rows, DAY),
                               {s: meta() for s in "abc"}, 3, DAY)["sources"]
        self.assertEqual((stats["a"]["read"], stats["b"]["read"], stats["c"]["error"]), (1, 1, 1))
        self.assertEqual(rows[0]["raw_leads"], 0)
        self.assertIsNone(rows[1]["raw_leads"])
        self.assertIsNone(rows[0]["verified_new"])

    def test_noise_and_duplicates_do_not_increase_score(self):
        rows = [obs("a", raw_leads=90000, duplicates=90000),
                obs("b", requests=10, verified_new=2, verified_corrections=1)]
        out = shadow.ranking(shadow.merge(None, rows, DAY),
                             {"a": meta(), "b": meta()}, 2, DAY)
        self.assertEqual(out["sources"]["a"]["score"], "1/10")
        self.assertEqual(out["sources"]["b"]["score"], "1/5")
        self.assertEqual(out["measuredSources"], 1)
        self.assertFalse(out["publicationAllowed"])

    def test_rare_and_transient_errors_get_exploration_and_limit(self):
        rows = [obs("popular", requests=10, verified_new=10, verified_corrections=0),
                shadow.observation("rare-error", "m", "2026-12-01T00:00:00+00:00", "error")]
        pool = {"popular": meta(), "rare-error": meta("B"), "new": meta("C"),
                "mandatory": meta(mandatory=True)}
        out = shadow.ranking(shadow.merge(None, rows, DAY), pool, 2, DAY)
        self.assertEqual(out["optionalProposed"], ["new", "popular"])
        self.assertEqual(out["mandatoryUnchanged"], ["mandatory"])
        self.assertEqual(out["explorationSlots"], 1)
        expanded = shadow.ranking(shadow.merge(None, rows, DAY), pool, 99, DAY)
        self.assertIn("rare-error", expanded["optionalProposed"])
        self.assertEqual(len(expanded["optionalProposed"]), 3)

    def test_unmeasured_region_tie_and_determinism(self):
        pool = {"a": meta("X"), "b": meta("X"), "c": meta("Y"), "d": meta("Z")}
        ledger = shadow.merge(None, [], DAY)
        first = shadow.ranking(ledger, pool, 4, DAY)
        self.assertEqual(first, shadow.ranking(ledger, dict(reversed(list(pool.items()))), 4, DAY))
        self.assertEqual(first["optionalProposed"][:2], ["a", "c"])
        self.assertEqual(len(first["coverageGroups"]), 3)

    def test_expiry_future_and_clock_rollback(self):
        old = shadow.observation("old", "m", "2026-01-01T00:00:00+00:00", "read")
        self.assertEqual(shadow.merge(None, [old], DAY)["rows"], [])
        with self.assertRaises(ValueError):
            shadow.merge(None, [obs("s")], DAY - dt.timedelta(days=1))
        with self.assertRaises(ValueError):
            shadow.merge(shadow.merge(None, [], DAY), [], DAY - dt.timedelta(days=1))
        with self.assertRaises(ValueError):
            obs("s", raw_leads=True)

    def test_concert_ambiguous_names_and_unmeasured_cost(self):
        reg = {"schema": "grossesondes.concert.sourcelist.v1", "venues": [
            {"id": "a", "name": "same", "priority": "P2"},
            {"id": "b", "name": "same", "priority": "P2"},
            {"id": "c", "name": "unique", "priority": "P1"}]}
        report = {"schema": "grossesondes.concert.intake.metrics.v1", "generatedAt": NOW,
                  "venueSources": [{"name": "same", "status": "fetched"},
                     {"name": "unique", "status": "fetched", "pagesChecked": 7, "candidatesDetected": 3}]}
        pool, rows, skipped = shadow.concert_inputs(report, reg)
        self.assertEqual(skipped, 1)
        self.assertEqual(rows[0]["source"], "concert:c")
        self.assertEqual(rows[0]["pages_read"], 7)
        self.assertIsNone(rows[0]["requests"])
        self.assertIsNone(rows[0]["confirmed_publications"])
        self.assertTrue(pool["concert:c"]["mandatory"])

    def test_festival_snapshot_does_not_admit_links_or_grant_authority(self):
        url = "https://example.org"
        registry = {"schema": "grossesondes.regional-festival-indexes.v1",
                    "indexes": [{"id": "a", "region": "B", "url": url}]}
        item = {"source_index": url, "checked_url": url, "page_kind": "ROOT",
                "publication_authorized": False, "region": "B", "status": "SCANNED",
                "lastAttempted": DAY.isoformat(), "thematic_links": 5}
        state = {"schema": "grossesondes.source-watch.v1",
                 "regional_festival_source_diagnostics_review_only": {
                     url: item, url + "/2": dict(item, checked_url=url + "/2", page_kind="PAGINATION"),
                     "https://other.example": item}}
        pool, rows, skipped = shadow.festival_inputs(state, registry)
        self.assertEqual(skipped, 2)
        self.assertEqual(list(pool), ["festival:a"])
        self.assertEqual(rows[0]["raw_leads"], 5)
        self.assertIsNone(rows[0]["verified_new"])
        self.assertEqual(len(shadow.merge(None, rows + rows, DAY)["rows"]), 1)

    def test_concurrent_replay_atomic_private_file(self):
        registry = {"schema": "grossesondes.concert.sourcelist.v1", "venues": [
            {"id": "x", "name": "X", "priority": "P2"}]}
        report = {"schema": "grossesondes.concert.intake.metrics.v1", "generatedAt": NOW,
                  "venueSources": [{"name": "X", "status": "fetched", "pagesChecked": 1}]}
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state.json"
            def run(_):
                return shadow.run(report, registry, state, "concerts", DAY, 1)
            with ThreadPoolExecutor(max_workers=4) as executor:
                results = list(executor.map(run, range(8)))
            self.assertTrue(all(result == results[0] for result in results))
            self.assertEqual(len(json.loads(state.read_text())["rows"]), 1)
            self.assertEqual(state.stat().st_mode & 0o777, 0o600)
            before = state.read_bytes()
            report["venueSources"][0]["pagesChecked"] = 2
            with self.assertRaises(ValueError):
                run(0)
            self.assertEqual(state.read_bytes(), before)

    def test_zero_budget_and_unknown_source(self):
        ledger = shadow.merge(None, [obs("unregistered", verified_new=100)], DAY)
        out = shadow.ranking(ledger, {"registered": meta()}, 0, DAY)
        self.assertEqual(out["optionalProposed"], [])
        self.assertNotIn("unregistered", out["sources"])
        self.assertFalse(out["publicationAllowed"])


if __name__ == "__main__":
    unittest.main()
