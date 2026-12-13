"""Synthetic-only provenance policy tests. No DNS, mailbox or real credentials."""
import datetime as dt
import hashlib
import hmac
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as org
from scripts import ondes_mail_provenance as provenance
from test_ondes_mail_organizers import ORG, SENDER, GO, PO, KEY, entry, evidence

NOW=dt.datetime(2026,12,8,12,0,tzinfo=dt.timezone.utc)
RAW=(b"From: Fixture <press@scene.example.invalid>\r\n"
     b"Authentication-Results: forged.invalid; dkim=pass; spf=pass; dmarc=pass\r\n"
     b"Subject: Concert\r\n\r\nConcert 2027-05-01\r\n")
# Only the fixture verifier knows this separate synthetic key.
FIXTURE_SIGNING_KEY=b"fixture-receipt-not-a-real-secret"


def receipt(raw=RAW,**changes):
    return {"schema":provenance.SCHEMA,"app":GO,
            "messageFingerprint":collector.fingerprint(KEY,GO,b"message",raw),
            "fromAddress":SENDER,"checkedAt":"2026-12-08T11:59:00Z",
            "spf":"pass","spfDomain":"scene.example.invalid",
            "dkim":"pass","dkimDomain":"scene.example.invalid",
            "dmarc":"pass","dmarcDomain":"scene.example.invalid",
            "fullBodyVerified":True,"fromHeaderVerified":True,**changes}


def signed(value):
    expected=hmac.digest(FIXTURE_SIGNING_KEY,org.canonical(value),"sha256")
    return lambda data:hmac.compare_digest(expected,hmac.digest(FIXTURE_SIGNING_KEY,data,"sha256"))


class ProvenanceTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db=collector.open_state(Path(folder.name)/"go.sqlite",GO,KEY)
        self.addCleanup(self.db.close)
        org.initialize(self.db,GO,KEY)
        org.record(self.db,GO,KEY,entry("register",organization=ORG))
        org.record(self.db,GO,KEY,entry("verify_identity",evidence=evidence()))

    def check(self,raw=RAW,*,attestation=None,verify=None,app=GO,key=KEY,now=NOW):
        result=provenance.evaluate(raw,app,key,self.db,now=now,
                                   attestation=attestation,verify_attestation=verify)
        for flag in ("senderAuthenticated","publicUseVerified","publicationAllowed"):
            self.assertFalse(result[flag])
        self.assertTrue(result["simulationOnly"])
        self.assertNotIn(SENDER,repr(result))
        return result

    def test_forged_headers_even_from_identified_address_are_not_authority(self):
        result=self.check()
        self.assertEqual(result["reason"],"trusted_receipt_unavailable")
        self.assertFalse(result["simulatedPolicyPassed"])
        value=receipt()
        self.assertEqual(self.check(attestation=value)["reason"],"trusted_receipt_unavailable")
        self.assertEqual(self.check(attestation=value,verify=lambda _:False)["reason"],
                         "attestation_untrusted")

    def test_detached_fixture_receipt_only_simulates_policy(self):
        value=receipt()
        with patch("socket.create_connection",side_effect=AssertionError):
            result=self.check(attestation=value,verify=signed(value))
        self.assertEqual(result["provenanceStatus"],"simulated_pass")
        self.assertEqual(result["identityLevel"],1)
        self.assertTrue(result["simulatedPolicyPassed"])

    def test_raw_body_and_application_binding(self):
        value=receipt()
        verify=signed(value)
        self.assertEqual(self.check(RAW+b"changed",attestation=value,verify=verify)["reason"],
                         "attestation_binding_mismatch")
        self.assertEqual(self.check(attestation=receipt(app=PO),verify=verify)["reason"],
                         "attestation_binding_mismatch")
        self.assertEqual(self.check(attestation=value,verify=verify,key=b"z"*32)["reason"],
                         "registry_held")
        self.assertEqual(self.check(attestation=value,verify=verify,app=PO)["reason"],
                         "registry_held")

    def test_attestation_tampering_and_clock_window(self):
        value=receipt()
        self.assertEqual(self.check(attestation={**value,"spf":"fail"},verify=signed(value))["reason"],
                         "attestation_untrusted")
        for date in ("2026-12-07T11:59:00Z","2026-12-08T12:06:00Z"):
            changed=receipt(checkedAt=date)
            self.assertEqual(self.check(attestation=changed,verify=signed(changed))["reason"],
                             "attestation_expired")

    def test_strict_alignment_full_body_and_from_coverage(self):
        for changes in ({"dkim":"fail"},{"dkimDomain":"sub.scene.example.invalid"},
                        {"dmarc":"fail"},{"dmarcDomain":"other.invalid"},
                        {"fullBodyVerified":False},{"fromHeaderVerified":False}):
            with self.subTest(changes=changes):
                value=receipt(**changes)
                self.assertEqual(self.check(attestation=value,verify=signed(value))["reason"],
                                 "authentication_or_alignment_insufficient")

    def test_spf_only_not_enough_but_absent_spf_with_aligned_dkim_is_possible(self):
        value=receipt(dkim="none",dkimDomain=None)
        self.assertFalse(self.check(attestation=value,verify=signed(value))["simulatedPolicyPassed"])
        value=receipt(spf="none",spfDomain=None)
        self.assertTrue(self.check(attestation=value,verify=signed(value))["simulatedPolicyPassed"])

    def test_revocation_blocks_even_valid_attestation(self):
        value=receipt()
        org.record(self.db,GO,KEY,entry("revoke"))
        verify=Mock(return_value=True)
        self.assertEqual(self.check(attestation=value,verify=verify)["reason"],"organizer_revoked")
        verify.assert_not_called()

    def test_ambiguous_or_unknown_sender_not_qualified(self):
        for raw in (RAW.replace(b"Subject:",b"From: rival@scene.example.invalid\r\nSubject:"),
                    RAW.replace(b"Fixture <press@scene.example.invalid>",
                                b"Team: press@scene.example.invalid;"),
                    RAW.replace(b"Fixture <press@scene.example.invalid>",
                                b"press@scene.example.invalid, other@scene.example.invalid")):
            self.assertEqual(self.check(raw)["reason"],"ambiguous_from")
        self.assertEqual(self.check(RAW.replace(b"press@scene.example.invalid",
                                                b"other@scene.example.invalid"))["reason"],
                         "organizer_unknown")

    def test_verifier_error_no_secret_leak(self):
        value=receipt()
        result=self.check(attestation=value,verify=Mock(side_effect=RuntimeError("secret fixture")))
        self.assertEqual(result["reason"],"provenance_held")
        self.assertNotIn("secret fixture",repr(result))


    def test_receipt_callback_cannot_change_signed_authentication_result(self):
        value=receipt(dkim="fail")
        verifier=signed(value)
        def mutate(payload):
            value["dkim"]="pass"
            return verifier(payload)
        result=self.check(attestation=value,verify=mutate)
        self.assertFalse(result["simulatedPolicyPassed"])
        self.assertEqual(result["reason"],"authentication_or_alignment_insufficient")
