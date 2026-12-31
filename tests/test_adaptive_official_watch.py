"""Private official-root measurement; no new fetch or editorial authority."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"festival-automation"))
import official_watch
import adaptive_official_watch as watch
from source_transport_observation import new_cost, measure_download

URL="https://festival.example.org/programme"
SECOND="https://festival-autre.example.org/programme"
TODAY="2026-12-31"
NOW=datetime(2026,12,31,9,tzinfo=timezone.utc)
INVENTORY={URL:{"url":URL,"slugs":["festival-2027","festival-2026"],"urgent":True},
           SECOND:{"url":SECOND,"slugs":["autre-2027"],"urgent":False}}
SIGNALS=dict.fromkeys(watch.SIGNALS,0)


def cost(dispatches=2,failed=0):
    c=new_cost()
    c["kinds"]["root"].update(logicalCalls=1,dispatches=dispatches,elapsedMs=45,failedCalls=failed)
    return c


def pair(url=URL,when=NOW,fp="changed",complete=True,html=True,c=None,signals=None):
    return watch.sample(url,when,TODAY,c or cost(),html,fp,complete,
                        (dict(SIGNALS,lineup=2) if signals is None else signals) if complete else None)


class AdaptiveOfficialWatchTests(unittest.TestCase):
    def test_exact_replay_and_unknown_utility(self):
        sample=pair()
        first=watch.build(None,[sample],INVENTORY,NOW)
        self.assertEqual(first,watch.build(first,[sample],INVENTORY,NOW))
        source=watch.identity(URL)
        self.assertEqual(first["latest"]["recentDiagnostics"][source]["lineupReviewOnly"],2)
        self.assertEqual(first["latest"]["recentDiagnostics"][source]["changed"],1)
        self.assertEqual(first["latest"]["sources"][source]["score"],"1/10")
        self.assertIsNone(first["latest"]["sourceRewards"])
        self.assertEqual(first["latest"]["optionalProposed"],[])
        self.assertFalse(first["latest"]["publicationAllowed"])
        self.assertNotIn(URL,json.dumps(first))

    def test_two_same_day_attempts_are_not_collapsed(self):
        initial=watch.build(None,[pair(fp="baseline")],INVENTORY,NOW)
        result=watch.build(initial,[pair(when=NOW.replace(hour=8),fp="unchanged")],INVENTORY,NOW)
        data=result["latest"]["recentDiagnostics"][watch.identity(URL)]
        self.assertEqual(data["attempts"],2)
        self.assertEqual(data["baseline"],1)
        self.assertEqual(data["unchanged"],1)
        self.assertEqual(result["latest"]["sources"][watch.identity(URL)]["totalsRecent"]["requests"]["total"],4)

    def test_root_read_and_analysis_failure_are_distinct(self):
        parsed=pair(fp=None,complete=False,html=True)
        downstream=pair(when=NOW.replace(hour=8),fp="changed",complete=False,html=True)
        failed=pair(when=NOW.replace(hour=7),fp=None,complete=False,html=False,c=cost(failed=1))
        held=pair(when=NOW.replace(hour=6),fp=None,complete=False,html=False,c=cost(0,1))
        result=None
        for item in (parsed,downstream,failed,held):
            result=watch.build(result,[item],INVENTORY,NOW)
        counts=result["latest"]["recentDiagnostics"][watch.identity(URL)]
        self.assertEqual(counts["htmlRead"],2)
        self.assertEqual(counts["completed"],0)
        self.assertEqual(counts["errors"],3)
        self.assertEqual(counts["held"],1)
        self.assertNotIn("lineupReviewOnly",counts)

    def test_unmeasured_and_nonroot_transport_excluded(self):
        self.assertIsNone(pair(c=new_cost()))
        c=cost();c["kinds"]["auxiliary"].update(logicalCalls=1,dispatches=1)
        self.assertIsNone(pair(c=c))
        self.assertIsNone(pair(c=cost(0)))
        self.assertIsNone(pair(when=NOW.replace(day=30)))

    def test_dedup_shared_url_and_unregistered_source(self):
        with self.assertRaises(ValueError):
            watch.build(None,[pair(),pair()],INVENTORY,NOW)
        with self.assertRaises(ValueError):
            watch.build(None,[pair(url="https://unknown.example.org/")],INVENTORY,NOW)
        result=watch.build(None,[pair(),pair(SECOND)],INVENTORY,NOW)
        self.assertEqual(result["latest"]["configuredOfficialRoots"],2)
        self.assertEqual(result["latest"]["currentMeasuredRoots"],2)

    def test_injected_editorial_counter_or_conflict_fails_closed(self):
        initial=watch.build(None,[pair()],INVENTORY,NOW)
        edited=deepcopy(initial);edited["ledger"]["rows"][0]["verified_new"]=2
        with self.assertRaises(ValueError):
            watch.build(edited,[pair(when=NOW.replace(hour=8))],INVENTORY,NOW)
        with self.assertRaises(ValueError):
            watch.build(initial,[pair(fp="baseline")],INVENTORY,NOW)
        with self.assertRaises(ValueError):
            watch.build(initial,[pair(when=NOW.replace(hour=10))],INVENTORY,NOW)

    def test_signals_use_exact_edition_and_do_not_read_previous_source(self):
        report={k:[] for k in ("structured_candidates","ticket_status_observed",
                              "ticket_link_leads_review_only","linked_edition_leads_review_only")}
        report["structured_candidates"].append({"slug":"unrelated"})
        starts=watch.begin(report)
        report["structured_candidates"].append({"source_url":URL,"slug":"festival-2027",
            "observed_at":TODAY,"publication_authorized":False,
            "hints":{"startDate":"2027-01-02","endDate":"2027-01-03","new_performers":["Fixture"],"offer_prices_eur":[20]}})
        counts=watch.signal_counts(report,starts,URL,INVENTORY[URL]["slugs"],TODAY)
        self.assertEqual((counts["date"],counts["lineup"],counts["price"]),(1,1,1))
        report["structured_candidates"][-1]["source_url"]=SECOND
        with self.assertRaises(ValueError):
            watch.signal_counts(report,starts,URL,INVENTORY[URL]["slugs"],TODAY)

    def test_private_atomic_storage_rejects_bad_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            self.assertTrue(watch.save(root,[pair()],INVENTORY,NOW))
            target=root/watch.FILE
            saved=target.read_bytes()
            self.assertFalse(watch.save(root,[],INVENTORY,NOW))
            self.assertEqual(target.read_bytes(),saved)
            target.write_text("{}")
            with self.assertRaises((ValueError,KeyError)):
                watch.save(root,[pair()],INVENTORY,NOW)
            self.assertEqual(target.read_text(),"{}")

    def test_live_reader_path_keeps_existing_selection_and_is_optional(self):
        today=NOW.astimezone(ZoneInfo("Europe/Paris")).date()
        from test_official_watch import catalogue
        doc=catalogue()
        calls=[]
        def reader(url):
            calls.append(url)
            with measure_download() as counter:
                counter.dispatch()
                return "<html>"+"festival punk programmation officielle "*8+"</html>"
        # Replace the actual network reader with a controlled instrumented
        # reader; explicit fixture loaders do not invoke the origin network.
        with tempfile.TemporaryDirectory() as tmp, patch.object(official_watch,"get_page",reader), patch.object(official_watch,"datetime") as clock:
            clock.now.return_value=NOW
            report=official_watch.run(tmp,today.isoformat(),limit=3,download_json=lambda _:doc,download_page=reader)
            self.assertEqual(len(calls),3)
            self.assertEqual(len(report["scanned"]),3)
            record=json.loads((Path(tmp)/watch.FILE).read_text())
            self.assertEqual(record["latest"]["currentMeasuredRoots"],3)
            self.assertEqual(sum(r["requests"] for r in record["ledger"]["rows"]),3)
            with patch.object(watch,"save",side_effect=ValueError("test")):
                later=official_watch.run(tmp,today.isoformat(),limit=3,download_json=lambda _:doc,download_page=reader)
            self.assertEqual(len(calls),6)
            self.assertTrue(later["adaptiveOfficialWatchHeld"])
            self.assertEqual(len(later["scanned"]),3)

    def test_workflow_only_stages_private_checkpoint(self):
        c=(ROOT/".github/workflows/grossesondes-festivals-private-intake-on-public-runners.yml").read_text()
        self.assertIn("git add -- automation-intake/grossesondes/adaptive-official-watch.json",c)
        self.assertNotIn("git add -- automation-intake/grossesondes/adaptive-official-watch.json.lock",c)


if __name__=="__main__":
    unittest.main()
