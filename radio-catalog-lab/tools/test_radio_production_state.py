import base64
import copy
import unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from radio_daily_v9_generator import digest,encode
from radio_daily_baseline_verify import strict_json
from radio_daily_release_context import STATE_FILES
from radio_daily_maintenance_preview import build as maintenance
from radio_daily_logo_maintenance import build as logo
from radio_daily_missing_logo import build as missing
from radio_daily_status_preview import build as status
from radio_daily_repair_preview import build as repair
from radio_daily_repair_confirmation import build as confirm
from radio_daily_repair_plan import plan
from radio_production_state import prepare_state,STATE_REF
from test_radio_daily_baseline_selection import signed
from test_radio_daily_state_migration import setup,DAY


class ProductionStateTests(unittest.TestCase):
    def setUp(self):
        self.old,self.new,_=setup()
        self.old["release_sequence"]=10
        self.new["release_sequence"]=11
        for doc in (self.old,self.new):
            for s in doc["stations"]:
                s["logo"]=None
        self.key=Ed25519PrivateKey.generate()
        self.p,self.raw,self.anchor=self.sign(self.old,self.key)
        self.q,self.body,self.next_anchor=self.sign(self.new,self.key)
        sha=digest(self.raw)
        m=maintenance(self.raw,DAY,expected=sha,limit=20,
            probe=lambda u:dict(streamSha256=digest(u.encode()),verdict="audio_sample_ok",frameChain="mp3"))
        l=logo(self.raw,DAY,expected=sha)
        n=missing(self.raw,DAY,expected=sha,limit=0)
        d=dict(schemaVersion=1,scanDate=DAY,publicationAllowed=False,candidates=[])
        r=repair(self.raw,m,d,expected=sha)
        c=confirm(self.raw,r,expected=sha)
        st=status(self.raw,m,plan(self.raw,m,r,c,expected=sha),expected=sha)
        self.state=dict(maintenance=m,logo=l,missing=n,status=st,repair=r,confirmation=c)
    def sign(self,doc,key):
        pub=key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
        kid="radio-prod-"+digest(pub)[:24]
        p,raw=signed(doc,key,kid)
        return p,raw,dict(expected_sha=digest(raw),expected_sequence=doc["release_sequence"],
                          public_key=base64.b64encode(pub).decode(),key_id=kid)
    def run_state(self):
        return prepare_state(self.p,self.raw,self.q,self.body,old_anchor=self.anchor,
                             new_anchor=self.next_anchor,day=DAY,state=self.state)
    def test_same_key_migration(self):
        reports,r=self.run_state()
        self.assertEqual(r["state_ref"],STATE_REF)
        self.assertEqual(r["migration"]["streamHistoriesRetained"],1)
        self.assertEqual(reports[STATE_FILES["maintenance"]]["streams"],self.state["maintenance"]["streams"])
        self.assertFalse(r["remote_state_written"])
    def test_unchanged_release(self):
        self.q,self.body,self.next_anchor=self.p,self.raw,self.anchor
        reports,r=self.run_state()
        self.assertEqual(reports,{})
        self.assertEqual(r["mode"],"unchanged")
    def test_mixed_state_refused(self):
        self.state["logo"]["catalogBaselineSha256"]="a"*64
        with self.assertRaisesRegex(ValueError,"incompatible"):
            self.run_state()
    def test_key_rotation_refused(self):
        self.q,self.body,self.next_anchor=self.sign(self.new,Ed25519PrivateKey.generate())
        with self.assertRaisesRegex(ValueError,"rotation"):
            self.run_state()
    def test_changed_stream_discards_history(self):
        self.new["stations"][0]["streams"][0]["url"]="https://radio.example.org/new-stream"
        self.q,self.body,self.next_anchor=self.sign(self.new,self.key)
        reports,r=self.run_state()
        self.assertEqual(r["migration"]["streamHistoriesRetained"],0)
    def test_missing_state_refused(self):
        del self.state["logo"]
        with self.assertRaisesRegex(ValueError,"complete"):
            self.run_state()
