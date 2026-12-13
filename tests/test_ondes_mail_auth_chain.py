"""Independent synthetic DNS and receipt provenance must agree."""
import copy
import datetime as dt
import unittest
from unittest.mock import Mock, patch

from scripts import ondes_mail_auth_chain as chain
from scripts import ondes_mail_dns_dmarc as dns
from scripts import ondes_mail_organizers as org
from scripts import ondes_mail_provenance as provenance
from test_ondes_mail_dkim import signed_shape
from test_ondes_mail_dns_dmarc import snapshot, signed as sign_dns, PASS, DKIM_NAME
from test_ondes_mail_provenance import NOW, receipt, signed as sign_receipt
from test_ondes_mail_organizers import GO, PO, KEY, entry
import test_ondes_mail_provenance as fixtures


class AuthChainTests(unittest.TestCase):
    def setUp(self):
        self.case=fixtures.ProvenanceTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.db=self.case.db
        self.raw=signed_shape()
        self.snapshot=snapshot(self.raw)
        self.receipt=receipt(self.raw,checkedAt=NOW.strftime("%Y-%m-%dT%H:%M:%SZ"),
                             spf="none",spfDomain=None)

    def evaluate(self,*,raw=None,value=None,attestation=None,now=NOW,
                 dns_verifier=None,receipt_verifier=None,app=GO,key=KEY,crypto=PASS):
        value=self.snapshot if value is None else value
        attestation=self.receipt if attestation is None else attestation
        with patch.object(dns.dkim,"verify_fixture",return_value=crypto) as verifier, \
             patch("socket.create_connection",side_effect=AssertionError):
            result=chain.evaluate(self.raw if raw is None else raw,app,key,self.db,now=now,
                      snapshot=value,verify_fixture_snapshot=dns_verifier or sign_dns(value),
                      attestation=attestation,verify_attestation=receipt_verifier or sign_receipt(attestation))
        self.assertTrue(result["simulationOnly"])
        for flag in ("senderAuthenticated","publicUseVerified","publicationAllowed",
                     "dmarcVerified","spfVerified"):
            self.assertFalse(result[flag])
        self.assertNotIn("scene.example.invalid",repr(result))
        return result,verifier

    def test_both_independent_signatures_and_recomputed_crypto_required(self):
        result,verifier=self.evaluate()
        self.assertEqual(result["status"],"fixture_pass")
        self.assertTrue(result["combinedFixturePassed"])
        self.assertTrue(result["organizerRechecked"])
        verifier.assert_called_once()

    def test_receipt_untrusted_blocks_before_dns_or_crypto(self):
        other=Mock(return_value=True)
        result,verifier=self.evaluate(receipt_verifier=lambda _:False,dns_verifier=other)
        self.assertEqual(result["reason"],"receipt_policy_held")
        other.assert_not_called()
        verifier.assert_not_called()

    def test_dns_untrusted_or_crypto_failed_no_combined_pass(self):
        result,verifier=self.evaluate(dns_verifier=lambda _:False)
        self.assertEqual(result["reason"],"dns_dkim_policy_held")
        self.assertTrue(result["receiptPolicyPassed"])
        verifier.assert_not_called()
        result,verifier=self.evaluate(crypto={"status":"held"})
        self.assertFalse(result["combinedFixturePassed"])
        verifier.assert_called_once()

    def test_exact_message_and_account_binding(self):
        for kwargs in ({"raw":self.raw+b"Changed\r\n"},{"app":PO},{"key":b"z"*32}):
            result,verifier=self.evaluate(**kwargs)
            self.assertFalse(result["combinedFixturePassed"])
            verifier.assert_not_called()

    def test_dns_observation_after_receipt_and_future_receipt_held(self):
        for delta in (-1,1):
            changed={**self.receipt,"checkedAt":(NOW+dt.timedelta(seconds=delta)).strftime("%Y-%m-%dT%H:%M:%SZ")}
            result,verifier=self.evaluate(attestation=changed)
            self.assertEqual(result["reason"],"evidence_time_binding_held")
            verifier.assert_not_called()

    def test_expired_dns_not_rescued_by_valid_receipt(self):
        result,verifier=self.evaluate(now=NOW+dt.timedelta(seconds=300))
        self.assertEqual(result["reason"],"dns_dkim_policy_held")
        verifier.assert_not_called()

    def test_revocation_during_dns_verification(self):
        signer=sign_dns(self.snapshot)
        def revoke(payload):
            org.record(self.db,GO,KEY,entry("revoke"))
            return signer(payload)
        result,verifier=self.evaluate(dns_verifier=revoke)
        self.assertEqual(result["reason"],"organizer_changed")
        self.assertTrue(result["dnsDkimPolicyPassed"])
        self.assertFalse(result["combinedFixturePassed"])

    def test_caller_mutation_during_callbacks_cannot_change_validated_copy(self):
        original_dns=copy.deepcopy(self.snapshot)
        receipt_signer=sign_receipt(self.receipt)
        dns_signer=sign_dns(original_dns)
        def mutate(payload):
            self.snapshot["answers"][DKIM_NAME]["security"]="bogus"
            self.receipt["dkim"]="fail"
            return receipt_signer(payload)
        result,verifier=self.evaluate(receipt_verifier=mutate,dns_verifier=dns_signer)
        self.assertTrue(result["combinedFixturePassed"])
        verifier.assert_called_once()
        result,verifier=self.evaluate()
        self.assertFalse(result["combinedFixturePassed"])
        verifier.assert_not_called()

    def test_dns_and_receipt_signatures_cannot_be_substituted(self):
        result,verifier=self.evaluate(dns_verifier=sign_receipt(self.receipt))
        self.assertFalse(result["combinedFixturePassed"])
        verifier.assert_not_called()
        result,verifier=self.evaluate(receipt_verifier=sign_dns(self.snapshot))
        self.assertFalse(result["combinedFixturePassed"])
        verifier.assert_not_called()

    def test_bad_evidence_never_leaks_callback_exception(self):
        def fail(_):
            raise RuntimeError("private token")
        result,_=self.evaluate(dns_verifier=fail)
        self.assertFalse(result["combinedFixturePassed"])
        self.assertNotIn("private token",repr(result))
        result,verifier=self.evaluate(value={"padding":"x"*(chain.MAX_SNAPSHOT+1)})
        self.assertFalse(result["combinedFixturePassed"])
        verifier.assert_not_called()
