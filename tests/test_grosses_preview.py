import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from grossesondes_preview import audit,CAL_URL,HIS_URL

def samples():
    c={"schema":1,"generatedAt":"2026-10-25","festivals":[
      {"slug":f"festival-{i}-2027","name":"Festival test","status":"Confirmé","price":"20 €",
       "startDate":"2027-02-01","endDate":"2027-02-02"} for i in range(100)]}
    h={"schema":2,"updatedAt":"2026-10-22","knownFestivals":[
      {"slug":f"festival-historique-{i}","name":"Hist"} for i in range(170)]}
    p={"schema":"grossesondes.patch.v1","safe_to_publish":False,"generated_at":"2026-10-29",
       "source":{"festivals":{"url":CAL_URL,"generatedAt":c["generatedAt"],"count":100},
                 "history":{"url":HIS_URL,"updatedAt":h["updatedAt"],"count":170}},
       "additions":[{"slug":"nouveau-2027","status":"Dates à venir","showOnMap":False}],
       "updates":[{"slug":"festival-1-2027","changes":[{"field":"price","before":"20 €","after":"25 €"}],
                   "evidence":["https://example.org/billet"]}],
       "history_additions":[],"history_updates":[],"deferred":[]}
    return c,h,p

class TestGrossesPreview(unittest.TestCase):
    def test_cli_uses_verified_immutable_reference_not_live_json(self):
        import json
        import tempfile
        from unittest.mock import patch as mock
        import grossesondes_preview as preview
        import grossesondes_cloud_sync as sync
        c,h,p=samples()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"festivals.json").write_text(json.dumps(c),encoding="utf-8")
            (root/"festival-history.json").write_text(json.dumps(h),encoding="utf-8")
            manifest=root/"reference-manifest.json"
            manifest.write_text("{}",encoding="utf-8")
            with mock.object(preview,"ROOT",root), mock.object(preview,"load_patch",return_value=(p,"synthetic-patch")), mock.object(sync,"MANIFEST",manifest), mock.object(sync,"load_production",return_value={"festivals.json":c,"festival-history.json":h}) as guarded, mock.object(preview,"fetch_json",side_effect=AssertionError("direct live reference must not be used")), mock("builtins.print") as output:
                preview.main()
            guarded.assert_called_once_with({})
            report=json.loads(output.call_args.args[0])
            self.assertEqual(report["current_calendar"],100)
            self.assertEqual(report["fields_to_review"],1)
            self.assertIn("INTERDITE",report["publication"])
            self.assertEqual(report["deleted"],0)
            self.assertEqual(json.loads((root/"festivals.json").read_text()),c)

    def test_strict_preview(self):
        c,h,p=samples()
        z=audit(c,h,p,c,h)
        self.assertEqual(z["additions_to_review"],1)
        self.assertEqual(z["fields_to_review"],1)
        self.assertEqual(z["deleted"],0)
        self.assertIn("INTERDITE",z["publication"])
    def test_delete_historical_blocks(self):
        c,h,p=samples()
        old=dict(h,knownFestivals=h["knownFestivals"][:-1])
        with self.assertRaises(ValueError):audit(c,h,p,c,old)
    def test_changed_baseline_blocks(self):
        c,h,p=samples()
        old=dict(c,generatedAt="2026-10-29")
        with self.assertRaises(ValueError):audit(c,h,p,old,h)
    def test_unsafe_patch_blocks(self):
        c,h,p=samples();p["safe_to_publish"]=True
        with self.assertRaises(ValueError):audit(c,h,p,c,h)
    def test_wrong_before_blocks(self):
        c,h,p=samples();p["updates"][0]["changes"][0]["before"]="15 €"
        with self.assertRaises(ValueError):audit(c,h,p,c,h)
    def test_optional_catalogue_field_can_start_as_missing(self):
        c,h,p=samples()
        c["festivals"][2]["lineupByDate"]={"2027-02-01":["Groupe connu"]}
        p["updates"][0]["changes"]=[{
            "field":"lineupByDate","before":None,
            "after":{"2027-02-01":["Nouveau groupe"]}
        }]
        result=audit(c,h,p,c,h)
        self.assertEqual(result["fields_to_review"],1)

    def test_missing_field_with_nonnull_before_blocks(self):
        c,h,p=samples()
        c["festivals"][2]["lineupByDate"]={"2027-02-01":["Groupe connu"]}
        p["updates"][0]["changes"]=[{
            "field":"lineupByDate","before":[],
            "after":{"2027-02-01":["Nouveau groupe"]}
        }]
        with self.assertRaises(ValueError):audit(c,h,p,c,h)

    def test_unknown_existing_field_blocks(self):
        c,h,p=samples();p["updates"][0]["changes"][0]["field"]="age"
        with self.assertRaises(ValueError):audit(c,h,p,c,h)
    def test_duplicate_field_blocks(self):
        c,h,p=samples()
        p["updates"][0]["changes"]*=2
        with self.assertRaises(ValueError):audit(c,h,p,c,h)
    def test_invented_marker_blocks(self):
        c,h,p=samples()
        p["additions"][0]["showOnMap"]=True
        with self.assertRaises(ValueError):audit(c,h,p,c,h)
    def test_history_updates_block(self):
        c,h,p=samples()
        p["history_updates"]=[{"slug":"festival-historique-1"}]
        with self.assertRaises(ValueError):audit(c,h,p,c,h)
    def test_unknown_status_blocks(self):
        c,h,p=samples()
        p["additions"][0]["status"]="Affirmé"
        with self.assertRaises(ValueError):audit(c,h,p,c,h)
if __name__=="__main__":
    unittest.main()
