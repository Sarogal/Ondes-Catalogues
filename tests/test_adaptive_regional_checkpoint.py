"""Private, offline regional checkpoint regression tests."""
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "festival-automation"))
import adaptive_regional_checkpoint as checkpoint
from automation.common.source_transport_observation import new_cost
from regional_source_diagnostics import record_regional_diagnostics, KEY
from regional_festival_discovery import APPROVED, permitted_url

URL = "https://sortir.limoges.fr/agenda?keys=rock"
PAGE = URL + "&page=1"
SEEDS = [{"id": "na-limoges-rock", "region": "Nouvelle-Aquitaine", "url": URL}]
NOW = datetime(2026, 12, 31, 9, tzinfo=timezone.utc)
WHEN = "2026-12-31T08:00:00+00:00"


def row(url=URL, when=WHEN, method="urllib", status="SCANNED"):
    cost = new_cost()
    kind = "root" if url == URL else "auxiliary"
    cost["kinds"][kind].update(logicalCalls=1, dispatches=2, elapsedMs=50)
    return dict(index_url=URL, checked_url=url, region=SEEDS[0]["region"],
                page_kind="ROOT" if url == URL else "PAGINATION",
                status=status, publication_authorized=False, visible_anchors=9,
                thematic_links=7, transportObservedAt=when, transportMethod=method,
                transportObservation=cost)


def fixture(*rows):
    state = {"schema": "grossesondes.source-watch.v1"}
    report = {"schema": "grossesondes.source-watch-report.v1", "date": "2026-12-31",
              "regional_festival_publications": 0,
              "regional_festival_configured_sources_review_only": len(SEEDS),
              checkpoint.REPORT_KEY: list(rows)}
    record_regional_diagnostics(state, list(rows), APPROVED, report["date"], permitted_url)
    return report, state


def build(previous, report, state, shared=()):
    return checkpoint.build(previous, report, state, SEEDS, NOW, shared)


class RegionalCheckpointTests(unittest.TestCase):
    def test_root_and_page_separate_and_neutral(self):
        report, state = fixture(row(), row(PAGE))
        result = build(None, report, state)
        self.assertEqual(len(result["ledger"]["rows"]), 2)
        latest = result["latest"]
        self.assertEqual(latest["currentMeasuredRoots"], ["festival:na-limoges-rock"])
        self.assertEqual(latest["currentMeasuredPaginationAttempts"], 1)
        self.assertEqual(latest["measuredSources"], 0)
        self.assertEqual(latest["sources"]["festival:na-limoges-rock"]["score"], "1/10")
        self.assertEqual(latest["sources"]["festival:na-limoges-rock"]["totalsRecent"]["raw_leads"]["total"], 7)
        self.assertIsNone(latest["sourceRewards"])
        self.assertFalse(latest["publicationAllowed"])
        self.assertFalse(latest["selectionApplied"])
        self.assertNotIn(PAGE, json.dumps(result))
        self.assertEqual(latest["retainedTransportByMethod"]["regional_index_pagination:urllib"]["requests"], 2)

    def test_replay_and_new_attempt(self):
        report, state = fixture(row())
        initial = build(None, report, state)
        self.assertEqual(initial, build(initial, report, state))
        report2, state2 = fixture(row(when="2026-12-31T08:30:00+00:00"))
        newer = build(initial, report2, state2)
        self.assertEqual(len(newer["ledger"]["rows"]), 2)
        self.assertEqual(newer["latest"]["retainedTransportByMethod"]["regional_index_root:urllib"]["requests"], 4)

    def test_absent_mismatched_future_or_old_measurements(self):
        for mutate in [
            lambda r,s: r[checkpoint.REPORT_KEY][0].pop("transportObservation"),
            lambda r,s: s[KEY][URL].pop("transportObservation"),
            lambda r,s: r[checkpoint.REPORT_KEY][0].update(transportObservedAt="2026-12-31T11:00:00+00:00"),
            lambda r,s: r.update(date="2026-12-30"),
            lambda r,s: r[checkpoint.REPORT_KEY][0].update(publication_authorized=True),
            lambda r,s: r[checkpoint.REPORT_KEY][0].update(index_url="https://example.org/"),
            lambda r,s: r[checkpoint.REPORT_KEY].clear(),
        ]:
            report,state = fixture(row())
            mutate(report,state)
            self.assertIsNone(build(None,report,state))

    def test_future_agreed_by_both_is_not_measurement(self):
        report,state=fixture(row(when="2026-12-31T11:00:00+00:00"))
        self.assertIsNone(build(None,report,state))

    def test_bad_pagination_not_measured(self):
        report,state=fixture(row(URL+"&page=999"))
        self.assertIsNone(build(None,report,state))

    def test_shared_method_is_exact(self):
        report,state=fixture(row(method="dns_pinned"))
        self.assertIsNone(build(None,report,state))
        self.assertIsNotNone(build(None,report,state,{URL}))
        report,state=fixture(row())
        self.assertIsNone(build(None,report,state,{URL}))

    def test_missing_call_and_access_hold(self):
        attempt=row(status="INACCESSIBLE")
        attempt["transportObservation"]=new_cost()
        report,state=fixture(attempt)
        self.assertIsNone(build(None,report,state))
        attempt["transportObservation"]["kinds"]["root"].update(logicalCalls=1,failedCalls=1)
        report,state=fixture(attempt)
        result=build(None,report,state)
        self.assertEqual(result["ledger"]["rows"][0]["status"],"held")

    def test_duplicate_snapshot_and_editorial_injection_rejected(self):
        report,state=fixture(row(),row())
        with self.assertRaises(ValueError):
            build(None,report,state)
        report,state=fixture(row())
        result=build(None,report,state)
        result["ledger"]["rows"][0]["verified_new"]=1
        with self.assertRaises(ValueError):
            build(result,report,state)

    def test_atomic_private_checkpoint_and_no_overwrite_on_missing(self):
        report,state=fixture(row())
        with tempfile.TemporaryDirectory() as tmp:
            intake=Path(tmp)
            state_path=intake/"source-watch-state.json"
            state_path.write_text(json.dumps(state),encoding="utf-8")
            before=state_path.read_bytes()
            self.assertTrue(checkpoint.run(intake,report,SEEDS,NOW,()))
            target=intake/checkpoint.FILE
            saved=target.read_bytes()
            self.assertTrue(checkpoint.run(intake,report,SEEDS,NOW,()))
            self.assertEqual(target.read_bytes(),saved)
            report[checkpoint.REPORT_KEY]=[]
            self.assertFalse(checkpoint.run(intake,report,SEEDS,NOW,()))
            self.assertEqual(target.read_bytes(),saved)
            self.assertEqual(state_path.read_bytes(),before)
            target.unlink()
            target.symlink_to(state_path)
            with self.assertRaises(ValueError):
                checkpoint.run(intake,report,SEEDS,NOW,())

    def test_production_registry_and_workflow_private_only(self):
        seeds=checkpoint.load_indexes(checkpoint.read(ROOT/"festival-automation"/"regional_festival_indexes.json"),include_shared=True)
        pool,urls=checkpoint.pool_for(seeds)
        self.assertEqual(len(pool),len(seeds))
        self.assertTrue(any(s.startswith("festival:shared-") for s in pool))
        workflow=(ROOT/".github/workflows/grossesondes-festivals-private-intake-on-public-runners.yml").read_text()
        self.assertLess(workflow.index("run_private regions python"),workflow.index('if ! python "$ENGINE/adaptive_regional_checkpoint.py"'))
        self.assertIn("git add -- automation-intake/grossesondes/adaptive-regional-shadow.json",workflow)
        self.assertNotIn("git add -- automation-intake/grossesondes/adaptive-regional-shadow.json.lock",workflow)


if __name__ == "__main__":
    unittest.main()
