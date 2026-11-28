import unittest
from unittest.mock import patch
from types import SimpleNamespace
from radio_production_public_acceptance import verify_public_distribution
from radio_production_trust import BASE
from radio_daily_v9_generator import encode

class ProductionPublicAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.body=encode({"stations":[]})
        self.pointer=encode({"content_path":"releases/"+"a"*64+".json"})
        self.files={BASE+"pointer.json":self.pointer,BASE+"releases/"+"a"*64+".json":self.body}
        self.calls=[]
        self.p=patch("radio_production_public_acceptance.verify_release",return_value={"sequence":10})
        self.p.start()
        self.addCleanup(self.p.stop)
    def fetch(self,url,size):
        self.calls.append(url)
        return SimpleNamespace(status=200,effective_url=url,body=self.files[url])
    def run_verify(self,fetch=None):
        return verify_public_distribution(self.pointer,self.body,{},anchor={},fetch=fetch or self.fetch)
    def test_pointer_reread(self):
        r=self.run_verify()
        self.assertEqual(self.calls,[BASE+"pointer.json",BASE+"releases/"+"a"*64+".json",BASE+"pointer.json"])
        self.assertTrue(r["public_bytes_verified"])
        self.assertFalse(r["deployment_verified"])
    def test_mutated_body_refused(self):
        self.files[BASE+"releases/"+"a"*64+".json"]=b"bad"
        with self.assertRaisesRegex(ValueError,"mismatch"):
            self.run_verify()
    def test_redirect_refused(self):
        def fetch(url,size):
            return SimpleNamespace(status=200,effective_url=url+"/redirect",body=self.files[url])
        with self.assertRaisesRegex(ValueError,"mismatch"):
            self.run_verify(fetch)
    def test_changed_pointer_at_end_refused(self):
        def fetch(url,size):
            r=self.fetch(url,size)
            if len(self.calls)==3:
                r.body=b"changed"
            return r
        with self.assertRaisesRegex(ValueError,"mismatch"):
            self.run_verify(fetch)
