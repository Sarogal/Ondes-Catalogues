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

    def test_recovery_reuses_independent_status_gate(self):
        from test_radio_daily_status_preview import setup,run,DAY
        from radio_daily_repair_preview import build as repair
        from radio_daily_repair_confirmation import build as confirm
        from radio_daily_repair_plan import plan
        from radio_daily_status_preview import build as status_build
        from radio_daily_status_release_validation import expected_status_release
        doc=strict_json(setup(quarantined=True)[0])
        doc["release_sequence"]=10
        for row in doc["stations"]:
            row["logo"]=None
            row["streams"][0]["state"]="candidate"
        self.pointer,self.raw=signed(doc,self.key,self.anchor["key_id"])
        sha=digest(self.raw)
        self.anchor["expected_sha"]=sha
        m=st=None
        for day in ("2026-11-24","2026-11-25",DAY):
            m,st=run(self.raw,sha,day,m,st,positive=True)
        discovery=dict(schemaVersion=1,scanDate=DAY,publicationAllowed=False,candidates=[])
        repair_report=repair(self.raw,m,discovery,expected=sha)
        confirmation=confirm(self.raw,repair_report,expected=sha)
        repairs=plan(self.raw,m,repair_report,confirmation,expected=sha)
        st=status_build(self.raw,m,repairs,expected=sha,prior=st)
        evidence=dict(maintenance=m,repair=repair_report,confirmation=confirmation,status=st)
        candidate=expected_status_release(self.raw,expected_sha=sha,expected_sequence=10,day=DAY,**evidence)
        result,report=self.run_daily({"status":{"candidate":candidate,"evidence":evidence}},day=DAY)
        self.assertEqual(result,candidate)
        restored=strict_json(result)["stations"][0]
        self.assertEqual(restored["status"]["state"],"active")
        self.assertEqual(restored["streams"][0]["state"],"verified")
        self.assertEqual(restored["legacy_aliases"],doc["stations"][0]["legacy_aliases"])
        self.assertEqual(report["candidate_sequence"],11)
        self.assertFalse(report["publication_allowed"])
