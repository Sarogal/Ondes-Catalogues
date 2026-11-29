import unittest
from radio_production_artwork_source_review import prior_records,select_queue

DAY="2026-11-29"
SHA="a"*64

def station(sid,state="active"):
    return dict(go_station_id=sid,logo={"sha256":"b"*64},status={"state":state})

class ArtworkSourceRotationTests(unittest.TestCase):
    def setUp(self):
        self.eligible={s["go_station_id"]:s for s in (station("one"),station("two"),station("three","quarantined"))}
        self.row=dict(station_id="one",expected_image_sha256="b"*64,rights_verified=False,rehosting_authorized=False,outcome="source_held")
        self.prior=dict(schema_version=1,baseline_sha256=SHA,publication_allowed=False,rights_verified=False,catalogue_changed=False,scan_date=DAY,records=[self.row])
    def read(self):
        return prior_records(self.prior,self.eligible,sha=SHA,day=DAY)
    def test_same_day_no_repeat(self):
        self.assertEqual([s["go_station_id"] for s in select_queue(self.eligible,self.read(),DAY,8)],["two","three"])
    def test_next_day_unseen_first(self):
        self.assertEqual([s["go_station_id"] for s in select_queue(self.eligible,self.read(),"2026-11-30",8)],["two","three","one"])
    def test_mixed_baseline(self):
        self.prior["baseline_sha256"]="c"*64
        with self.assertRaises(ValueError):
            self.read()
    def test_rights_grant_rejected(self):
        self.row["rights_verified"]=True
        with self.assertRaises(ValueError):
            self.read()
    def test_digest_change_rejected(self):
        self.row["expected_image_sha256"]="c"*64
        with self.assertRaises(ValueError):
            self.read()
    def test_future_observation_rejected(self):
        self.row["observed_date"]="2026-11-30"
        with self.assertRaises(ValueError):
            self.read()
