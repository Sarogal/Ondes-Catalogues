import base64
import unittest
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from radio_daily_v9_generator import digest,encode
from radio_daily_baseline_verify import strict_json
from radio_production_daily_candidate import build_daily
from test_radio_daily_baseline_selection import signed
from test_radio_daily_repair_plan import fixture

class ProductionDailyCandidateTests(unittest.TestCase):
    def setUp(self):
        self.doc=strict_json(fixture()[0])
        self.doc["release_sequence"]=10
        for s in self.doc["stations"]:
            s["logo"]=None
        self.day="2026-11-28"
        self.key=Ed25519PrivateKey.generate()
        pub=self.key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
        kid="radio-prod-"+digest(pub)[:24]
        self.pointer,self.raw=signed(self.doc,self.key,kid)
        self.anchor=dict(public_key=base64.b64encode(pub).decode(),key_id=kid,
                         expected_sha=digest(self.raw),expected_sequence=10)
    def run_daily(self,ops=None,day=None):
        return build_daily(self.pointer,self.raw,anchor=self.anchor,day=day or self.day,operations=ops or {})
    def test_no_change_is_not_new_version(self):
        body,r=self.run_daily()
        self.assertIsNone(body)
        self.assertIsNone(r["candidate_sequence"])
        self.assertEqual(r["baseline_sequence"],10)
        self.assertFalse(r["publication_allowed"])
    def test_artwork_held_without_blocking_other_family(self):
        body,r=self.run_daily({"logo":{"unreviewed":True}})
        self.assertIsNone(body)
        self.assertEqual(r["held_operations"],["logo"])
    def test_unknown_operation_refused(self):
        with self.assertRaisesRegex(ValueError,"unknown"):
            self.run_daily({"fake":{}})
    def test_tampered_baseline_refused(self):
        self.raw+=b" "
        with self.assertRaises(ValueError):
            self.run_daily()
    def test_backdated_evidence_refused(self):
        with self.assertRaisesRegex(ValueError,"predates"):
            self.run_daily(day="2026-01-01")
    def test_artificial_release_refused(self):
        self.doc.update(release_sequence=11,generated_at=self.day+"T00:00:00Z")
        with patch("radio_production_daily_candidate.compose",return_value=encode(self.doc)):
            with self.assertRaisesRegex(ValueError,"artificial"):
                self.run_daily({"status":{}})
