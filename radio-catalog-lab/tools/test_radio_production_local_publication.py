import base64
import subprocess
import tempfile
import unittest
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from radio_daily_baseline_verify import strict_json
from radio_daily_v9_generator import digest
from radio_production_local_publication import rehearse_initial, REF
from test_radio_daily_baseline_selection import signed
from test_radio_daily_repair_plan import fixture


class ProductionLocalPublicationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)/"repo.git"
        self.objects = Path(tmp.name)/"objects"
        self.objects.mkdir()
        subprocess.run(["git","init","--bare",str(self.repo)],check=True,capture_output=True)
        self.doc = strict_json(fixture()[0])
        self.doc["release_sequence"] = 10
        for s in self.doc["stations"]:
            s["logo"] = None
        self.key = Ed25519PrivateKey.generate()
        public = self.key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
        kid = "radio-prod-"+digest(public)[:24]
        self.pointer,self.body = signed(self.doc,self.key,kid)
        self.anchor = dict(public_key=base64.b64encode(public).decode(),key_id=kid,
                           expected_sha=digest(self.body),expected_sequence=10)

    def git(self,*args):
        return subprocess.check_output(["git","--git-dir="+str(self.repo),*args])

    def run_publish(self,checkpoint=None):
        return rehearse_initial(self.repo,self.pointer,self.body,self.objects,
                                anchor=self.anchor,checkpoint=checkpoint)

    def test_initial_and_exact_retry(self):
        first = self.run_publish()
        retry = self.run_publish()
        self.assertEqual(first["commit"],retry["commit"])
        self.assertTrue(retry["resumed"])
        self.assertFalse(retry["publication_allowed"])
        self.assertFalse(retry["deployment_verified"])

    def test_interruption_after_resources(self):
        def stop(phase):
            if phase == "after_resources":
                raise RuntimeError("simulated interruption")
        with self.assertRaises(RuntimeError):
            self.run_publish(stop)
        self.assertNotIn(b"pointer.json",self.git("ls-tree","-r","--name-only",REF))
        self.assertTrue(self.run_publish()["resumed"])

    def test_interruption_after_pointer(self):
        def stop(phase):
            if phase == "after_pointer":
                raise RuntimeError("simulated acknowledgement loss")
        with self.assertRaises(RuntimeError):
            self.run_publish(stop)
        head = self.git("rev-parse",REF).decode().strip()
        self.assertEqual(self.run_publish()["commit"],head)

    def test_conflicting_ref_not_overwritten(self):
        def stop(phase):
            if phase == "after_resources":
                raise RuntimeError("simulated interruption")
        with self.assertRaises(RuntimeError):
            self.run_publish(stop)
        old = self.git("rev-parse",REF).decode().strip()
        self.doc["stations"][0]["display_name"] = "Different candidate"
        self.pointer,self.body = signed(self.doc,self.key,self.anchor["key_id"])
        self.anchor["expected_sha"] = digest(self.body)
        with self.assertRaises(ValueError):
            self.run_publish()
        self.assertEqual(self.git("rev-parse",REF).decode().strip(),old)
