"""Producer audit discovered official venue sources; no admission authority."""
import datetime as dt
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import discover

SOURCE = Path(__file__).with_name("sources.json")
EXPECTED = {
    "official-20261217-machine-moulin-rouge-paris": ("Paris","75","https://www.lamachinedumoulinrouge.com/agenda/?typevt=concert"),
    "official-20261217-bal-chavaux-montreuil": ("Montreuil","93","https://balchavaux.fr/agenda"),
    "official-20261217-bataclan-paris": ("Paris","75","https://www.bataclan.fr/programmation/"),
}


class ProducerVenueSourcesTests(unittest.TestCase):
    def test_exact_review_only_sources(self):
        manifest=json.loads(SOURCE.read_text(encoding="utf-8"))
        self.assertEqual(len({r["id"] for r in manifest["venues"]}),len(manifest["venues"]))
        rows={r["id"]:r for r in manifest["venues"]}
        for ident, expected in EXPECTED.items():
            row=rows[ident]
            self.assertEqual((row["city"],row["department"],row["url"]),expected)
            self.assertEqual(row["priority"],"P2")
            self.assertEqual(row["status"],"source_to_probe")
            self.assertFalse(row["publish_automatically"])
            self.assertNotIn("adapter",row)
            self.assertNotIn("latitude",row)
            self.assertNotIn("longitude",row)

    def test_existing_rotation_reaches_sources_without_exceeding_budget(self):
        # Deny all reads: inspect actual scanner scheduling without network.
        manifest=json.loads(SOURCE.read_text(encoding="utf-8"))
        p1={r["url"] for r in manifest["venues"] if r["priority"]=="P1"}
        p2={r["url"] for r in manifest["venues"] if r["priority"]=="P2"}
        seen=set()
        for i in range(len(p2)):
            day=dt.date(2026,12,17)+dt.timedelta(days=i)
            for slot in (0,1,2):
                calls=[]
                def deny(url, cache):
                    calls.append(url)
                    return False
                report=[]
                with patch.object(discover,"robots_allow",side_effect=deny):
                    self.assertEqual(discover.scan_venues(manifest,set(),day,report,max_p2=7,scan_slot=slot),[])
                self.assertEqual(set(calls)&p1,p1)
                self.assertLessEqual(len(set(calls)&p2),7)
                self.assertTrue(all("error" in row for row in report))
                seen.update(set(calls)&p2)
        self.assertTrue({row[2] for row in EXPECTED.values()}<=seen)
