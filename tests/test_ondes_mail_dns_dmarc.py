"""Synthetic DNS evidence tests; cryptographic library mocked in these tests."""
import base64
import datetime as dt
import hmac
import hashlib
import unittest
from unittest.mock import patch, Mock

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as org
from scripts import ondes_mail_dns_dmarc as dns
from test_ondes_mail_dkim import signed_shape, QUERY, KEY as DNS_KEY
from test_ondes_mail_organizers import GO, PO, KEY
from test_ondes_mail_provenance import NOW

DKIM_NAME=QUERY.decode()
DMARC_NAME="_dmarc.scene.example.invalid."
FIXTURE_KEY=b"synthetic-dns-attestation-only"
PASS={"status":"fixture_cryptographic_pass","cryptographicDkimPassed":True,
      "strictDomainAlignmentVerified":True,"canonicalizedFullBodyVerified":True}


def chunks(raw):
    return [base64.b64encode(raw[i:i+200]).decode() for i in range(0,len(raw),200)]


def answer(name,raw,*,security="secure",outcome="answer",ttl=300):
    return {"name":name,"type":"TXT","security":security,"outcome":outcome,"ttl":ttl,
            "records":[chunks(r) for r in raw]}


def snapshot(raw,*,policy=b"v=DMARC1; p=reject; adkim=s",app=GO):
    return {"schema":dns.SCHEMA,"app":app,
            "messageFingerprint":collector.fingerprint(KEY,app,b"message",raw),
            "capturedAt":NOW.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "answers":{DKIM_NAME:answer(DKIM_NAME,[DNS_KEY]),
                       DMARC_NAME:answer(DMARC_NAME,[policy])}}


def signed(value):
    expected=hmac.digest(FIXTURE_KEY,org.canonical(value),"sha256")
    return lambda data:hmac.compare_digest(expected,hmac.digest(FIXTURE_KEY,data,"sha256"))


class DnsDmarcTests(unittest.TestCase):
    def setUp(self):
        self.raw=signed_shape()
        self.value=snapshot(self.raw)

    def evaluate(self,*,value=None,raw=None,now=NOW,verify=None,app=GO,result=PASS):
        value=self.value if value is None else value
        raw=self.raw if raw is None else raw
        verify=signed(value) if verify is None else verify
        with patch.object(dns.dkim,"verify_fixture",return_value=result) as crypto:
            checked=dns.evaluate(raw,app,KEY,now=now,snapshot=value,verify_fixture_snapshot=verify)
        for flag in ("senderAuthenticated","publicUseVerified","publicationAllowed",
                     "dmarcVerified","spfVerified"):
            self.assertFalse(checked[flag])
        self.assertTrue(checked["simulationOnly"])
        self.assertNotIn("scene.example.invalid",repr(checked))
        return checked,crypto

    def held(self,reason,**kwargs):
        checked,crypto=self.evaluate(**kwargs)
        self.assertEqual(checked["status"],"held")
        self.assertEqual(checked["reason"],reason)
        crypto.assert_not_called()

    def test_exact_snapshot_and_recomputed_signature(self):
        result,crypto=self.evaluate()
        self.assertEqual(result["status"],"fixture_pass")
        self.assertTrue(result["strictDmarcFixturePassed"])
        crypto.assert_called_once_with(self.raw,{QUERY:DNS_KEY})

    def test_policy_is_not_authentication(self):
        for p in (b"none",b"quarantine",b"reject"):
            value=snapshot(self.raw,policy=b"v=DMARC1; p="+p)
            result,crypto=self.evaluate(value=value,result={"status":"held"})
            self.assertEqual(result["reason"],"dkim_not_verified")
            self.assertTrue(result["directPolicyFound"])
            self.assertFalse(result["strictDmarcFixturePassed"])
            crypto.assert_called_once()

    def test_no_trust_in_forged_snapshot_or_dns_security_flag(self):
        self.held("dns_snapshot_untrusted",verify=lambda _:False)
        verify=signed(self.value)
        self.value["answers"][DKIM_NAME]["records"]=[chunks(b"v=DKIM1; p=AAAA")]
        self.held("dns_snapshot_untrusted",verify=verify)
        for security in ("insecure","bogus","indeterminate"):
            self.value=snapshot(self.raw)
            self.value["answers"][DKIM_NAME]["security"]=security
            self.held("dns_security_held")

    def test_binding_exact_message_account_and_queries(self):
        self.held("dns_binding_held",raw=self.raw+b"Modified\r\n")
        self.held("dns_binding_held",app=PO)
        self.value["answers"]["extra.invalid."]=answer("extra.invalid.",[b"test"])
        self.held("dns_binding_held")

    def test_ttl_and_clock_bounds(self):
        self.held("dns_stale",now=NOW+dt.timedelta(seconds=300))
        self.held("dns_stale",now=NOW-dt.timedelta(seconds=1))
        self.value["answers"][DKIM_NAME]["ttl"]=0
        self.held("dns_ttl_held")

    def test_missing_and_temporary_responses_are_distinct(self):
        for name,outcome,reason in (
            (DKIM_NAME,"nxdomain","dkim_key_missing"),
            (DKIM_NAME,"nodata","dkim_key_missing"),
            (DMARC_NAME,"nodata","dmarc_direct_policy_missing"),
            (DKIM_NAME,"temporary_error","dns_temporary_error")):
            self.value=snapshot(self.raw)
            self.value["answers"][name]=answer(name,[],outcome=outcome)
            self.held(reason)

    def test_ambiguous_keys_and_dmarc_records_held(self):
        self.value["answers"][DKIM_NAME]["records"]=[chunks(DNS_KEY),chunks(DNS_KEY)]
        self.held("dkim_key_ambiguous")
        self.value=snapshot(self.raw)
        self.value["answers"][DMARC_NAME]["records"]=[chunks(b"v=DMARC1; p=none"),
                                                       chunks(b"v=DMARC1; p=reject")]
        self.held("dmarc_policy_ambiguous_or_missing")

    def test_invalid_policy_and_non_dmarc_txt(self):
        for policy in (b"v=DMARC1; p=invalid",b"v=DMARC1; p=reject; p=none",
                       b"v=DMARC1; p=reject; adkim=x",b"v=DMARC1; p=reject; t=x"):
            self.held("dmarc_policy_held",value=snapshot(self.raw,policy=policy))
        self.held("dmarc_policy_ambiguous_or_missing",
                  value=snapshot(self.raw,policy=b"ordinary TXT"))

    def test_txt_fragments_joined_but_records_not_merged(self):
        self.value["answers"][DMARC_NAME]["records"]=[
            [base64.b64encode(b"v=DMARC1; ").decode(),base64.b64encode(b"p=none").decode()],
            chunks(b"unrelated TXT")]
        result,_=self.evaluate()
        self.assertEqual(result["policy"],"none")
        self.assertEqual(result["status"],"fixture_pass")
        self.value["answers"][DMARC_NAME]["records"]=[["not-base64!"]]
        self.held("dns_record_held")


    def test_callback_mutation_cannot_change_signed_dns_policy(self):
        original=signed(self.value)
        def mutate(payload):
            self.value["answers"][DKIM_NAME]["security"]="bogus"
            self.value["answers"][DKIM_NAME]["records"]=[chunks(b"v=DKIM1; p=AAAA")]
            return original(payload)
        result,crypto=self.evaluate(verify=mutate)
        self.assertEqual(result["status"],"fixture_pass")
        crypto.assert_called_once_with(self.raw,{QUERY:DNS_KEY})
        self.held("dns_security_held")
