"""Exact measured first-discovery provenance, without editorial authority."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"festival-automation"))
import adaptive_regional_discovery_links as links
import adaptive_regional_checkpoint as checkpoint
from test_adaptive_regional_checkpoint import fixture, row, SEEDS, NOW, URL, PAGE, KEY

DETAIL="https://sortir.limoges.fr/agenda/festival-metal-2027"
DAY="2026-12-31"


def inputs(page=URL, *extra):
    report,state=fixture(row(page),*extra)
    entry={"candidate_url":DETAIL,"title":"Festival Metal 2027",
           "source_index":URL,"region":SEEDS[0]["region"],"source_page":page,
           "firstSeen":DAY,"lastSeen":DAY,"status":"UNVERIFIED_THEME_LINK",
           "discovery_signal":"test","historical_name_slug":None,
           "date_verified":False,"publication_authorized":False}
    report[links.REPORT]=[{**entry,"new_this_pass":True}]
    state[links.PENDING]={DETAIL:entry}
    return report,state


def build(previous,report,state,now=NOW):
    return checkpoint.build(previous,report,state,SEEDS,now,())


class DiscoveryLinkTests(unittest.TestCase):
    def test_exact_first_discovery_bound_to_measured_root(self):
        report,state=inputs()
        result=build(None,report,state)
        record=result["discoveryLinks"]["rows"][0]
        self.assertEqual(record["pageDigest"],links.digest(URL))
        self.assertEqual(record["detailDigest"],links.digest(DETAIL))
        self.assertEqual(record["titleDigest"],links.digest("Festival Metal 2027"))
        self.assertEqual(record["source"],"festival:na-limoges-rock")
        self.assertEqual(record["method"],"regional_index_root:urllib")
        self.assertEqual(record["when"],result["ledger"]["rows"][0]["when"])
        self.assertFalse(result["discoveryLinks"]["publicationAllowed"])
        self.assertIsNone(result["discoveryLinks"]["sourceRewards"])
        self.assertNotIn(DETAIL,json.dumps(result))
        self.assertEqual(result,build(result,report,state))

    def test_pagination_not_credited_to_root(self):
        report,state=inputs(PAGE,row(URL))
        result=build(None,report,state)
        record=result["discoveryLinks"]["rows"][0]
        self.assertEqual(record["pageDigest"],links.digest(PAGE))
        self.assertTrue(record["method"].startswith("regional_index_pagination:"))
        self.assertNotEqual(record["pageDigest"],links.digest(URL))

    def test_legacy_or_rescan_without_first_discovery_no_credit(self):
        report,state=inputs()
        for field,value in (("firstSeen","2026-12-30"),("new_this_pass",False)):
            r,s=deepcopy(report),deepcopy(state)
            r[links.REPORT][0][field]=value
            if field!="new_this_pass":s[links.PENDING][DETAIL][field]=value
            self.assertEqual(build(None,r,s)["discoveryLinks"]["rows"],[])
        report.pop(links.REPORT)
        self.assertEqual(build(None,report,state)["discoveryLinks"]["rows"],[])

    def test_overwritten_origin_or_title_is_not_attributed(self):
        report,state=inputs(PAGE,row(URL))
        for field,value in (("source_page",URL),("title","Other festival")):
            s=deepcopy(state);s[links.PENDING][DETAIL][field]=value
            self.assertEqual(build(None,report,s)["discoveryLinks"]["rows"],[])

    def test_duplicate_or_authorized_or_bad_domain_no_credit(self):
        report,state=inputs()
        r=deepcopy(report);r[links.REPORT].append(r[links.REPORT][0])
        self.assertEqual(build(None,r,state)["discoveryLinks"]["rows"],[])
        for field,value in (("publication_authorized",True),("date_verified",True),
                            ("source_page","https://example.org/")):
            r,s=deepcopy(report),deepcopy(state)
            r[links.REPORT][0][field]=value;s[links.PENDING][DETAIL][field]=value
            self.assertEqual(build(None,r,s)["discoveryLinks"]["rows"],[])

    def test_no_measured_origin_or_zero_raw_links(self):
        report,state=inputs(PAGE,row(URL))
        report[checkpoint.REPORT_KEY][0].pop("transportObservation")
        self.assertEqual(build(None,report,state)["discoveryLinks"]["rows"],[])
        report,state=inputs()
        report[checkpoint.REPORT_KEY][0]["thematic_links"]=0
        state[KEY][URL]["thematic_links"]=0
        self.assertEqual(build(None,report,state)["discoveryLinks"]["rows"],[])

    def test_more_claims_than_measured_links_held(self):
        report,state=inputs()
        report[checkpoint.REPORT_KEY][0]["thematic_links"]=1
        state[KEY][URL]["thematic_links"]=1
        other=DETAIL+"-other";entry={**state[links.PENDING][DETAIL],"candidate_url":other}
        report[links.REPORT].append({**entry,"new_this_pass":True})
        state[links.PENDING][other]=entry
        self.assertEqual(build(None,report,state)["discoveryLinks"]["rows"],[])

    def test_previous_origin_retained_without_new_discovery(self):
        report,state=inputs()
        first=build(None,report,state)
        r,s=fixture(row(when="2026-12-31T08:30:00+00:00"))
        next_result=build(first,r,s)
        self.assertEqual(next_result["discoveryLinks"],first["discoveryLinks"])
        self.assertEqual(len(next_result["ledger"]["rows"]),2)

    def test_resurfaced_detail_keeps_both_attempts_and_marks_ambiguity(self):
        report,state=inputs()
        first=build(None,report,state)
        report2,state2=inputs(PAGE)
        second=build(first,report2,state2)
        self.assertEqual(len(second["discoveryLinks"]["rows"]),2)
        self.assertEqual(second["discoveryLinks"]["ambiguousDetailDigests"],1)

    def test_conflicting_retained_origin_fails_closed(self):
        report,state=inputs()
        first=build(None,report,state)
        first["discoveryLinks"]["rows"][0]["method"]="regional_index_root:dns_pinned"
        with self.assertRaises(ValueError):build(first,report,state)
        first=build(None,report,state)
        first["discoveryLinks"]["rows"].append(first["discoveryLinks"]["rows"][0])
        with self.assertRaises(ValueError):build(first,report,state)

    def test_prunes_with_transport_retention(self):
        report,state=inputs()
        first=build(None,report,state)
        later=datetime(2027,4,2,9,tzinfo=timezone.utc)
        self.assertEqual(links.build(first["discoveryLinks"],report,state,[],{"rows":[]},
                                     SEEDS,later)["rows"],[])

if __name__=="__main__":
    unittest.main()
