"""Offline DKIM policy tests. Mocked library calls are not crypto validation."""
import base64
import importlib.metadata
import unittest
from unittest.mock import patch, Mock

from scripts import ondes_mail_dkim as dkim
from scripts import ondes_mail_dkim_preflight as preflight

RAW=preflight.RAW
QUERY=preflight.QUERY
KEY=b"v=DKIM1; k=rsa; p="+base64.b64encode(b"synthetic-not-an-rsa-key")


def signed_shape(*,changes=None,extra=b""):
    fields={"v":"1","a":"rsa-sha256","c":"relaxed/simple",
            "d":"scene.example.invalid","s":"fixture",
            "h":"from:subject:date:mime-version:content-type:content-transfer-encoding",
            "bh":base64.b64encode(b"x"*32).decode(),
            "b":base64.b64encode(b"x"*256).decode()}
    fields.update(changes or {})
    return b"DKIM-Signature: "+("; ".join(k+"="+v for k,v in fields.items())).encode()+extra+b"\r\n"+RAW


class DkimPolicyTests(unittest.TestCase):
    def assert_held(self,raw,reason=None,records=None):
        with patch.object(dkim,"library") as library:
            result=dkim.verify_fixture(raw,{QUERY:KEY} if records is None else records)
        self.assertEqual(result["status"],"held")
        self.assertFalse(result["cryptographicDkimPassed"])
        for flag in ("senderAuthenticated","publicUseVerified","publicationAllowed",
                     "dmarcVerified","spfVerified"):
            self.assertFalse(result[flag])
        if reason:
            self.assertEqual(result["reason"],reason)
        library.assert_not_called()

    def test_strict_fixture_domain_and_exact_signed_headers(self):
        domain,name=dkim.inspect(signed_shape())
        self.assertEqual((domain,name),("scene.example.invalid",QUERY))
        self.assert_held(signed_shape(changes={"d":"other.invalid"}),"alignment_held")
        self.assert_held(signed_shape().replace(b"@scene.example.invalid>",b"@example.org>"),
                         "fixture_domain_required")
        self.assert_held(signed_shape(changes={"s":"../../fixture"}),"selector_held")

    def test_forged_results_missing_duplicate_or_malformed_signature(self):
        self.assert_held(b"Authentication-Results: forged.invalid; dkim=pass; dmarc=pass\r\n"+RAW,
                         "signature_count_held")
        raw=signed_shape()
        self.assert_held(raw.split(b"\r\n",1)[0]+b"\r\n"+raw,"signature_count_held")
        self.assert_held(signed_shape(extra=b"; d=other.invalid"),"dkim_tags_held")

    def test_no_partial_body_sha1_or_relaxed_body(self):
        for changes,reason in (
            ({"l":"20"},"signature_policy_held"),
            ({"a":"rsa-sha1"},"signature_policy_held"),
            ({"c":"relaxed/relaxed"},"canonicalization_held"),
            ({"q":"other"},"signature_policy_held"),
            ({"i":"other@scene.example.invalid"},"identity_held"),
            ({"b":base64.b64encode(b"x"*128).decode()},"signature_policy_held"),
        ):
            with self.subTest(changes=changes):
                self.assert_held(signed_shape(changes=changes),reason)

    def test_unsigned_mime_or_duplicate_from_and_subject(self):
        raw=signed_shape(changes={"h":"from:subject:date:mime-version:content-type"})
        self.assert_held(raw,"signed_headers_held")
        raw=signed_shape()
        self.assert_held(b"From: other@scene.example.invalid\r\n"+raw,"from_held")
        self.assert_held(b"Subject: injected\r\n"+raw,"signed_headers_held")
        self.assert_held(raw.replace(b"\r\n",b"\n"),"message_held")

    def test_missing_revoked_or_ambiguous_dns_key_fails_before_library(self):
        raw=signed_shape()
        self.assert_held(raw,"fixture_dns_held",records={})
        self.assert_held(raw,"fixture_dns_held",records={QUERY:KEY,b"extra.invalid.":KEY})
        for key in (b"v=DKIM1; p=",KEY+b"; t=y",KEY+b"; k=rsa",
                    b"v=DKIM1; k=ed25519; p=AAAA"):
            with self.subTest(key=key):
                self.assert_held(raw,records={QUERY:key})

    def test_library_missing_is_explicit_and_never_fallback(self):
        with patch.object(dkim,"library",side_effect=importlib.metadata.PackageNotFoundError):
            result=dkim.verify_fixture(signed_shape(),{QUERY:KEY})
        self.assertEqual(result["reason"],"dkim_dependency_unavailable")
        self.assertFalse(result["cryptographicDkimPassed"])

    def test_mock_library_exact_query_binding_and_no_admission(self):
        fake=Mock()
        def verify(*,idx,dnsfunc):
            self.assertEqual(idx,0)
            self.assertEqual(dnsfunc(QUERY),KEY)
            return True
        fake.DKIM.return_value.verify.side_effect=verify
        with patch.object(dkim,"library",return_value=fake):
            result=dkim.verify_fixture(signed_shape(),{QUERY:KEY})
        self.assertEqual(result["status"],"fixture_cryptographic_pass")
        self.assertTrue(result["cryptographicDkimPassed"])
        self.assertEqual(fake.DKIM.call_args.kwargs["minkey"],2048)
        self.assertFalse(result["senderAuthenticated"])
        self.assertFalse(result["dmarcVerified"])
        self.assertFalse(result["publicationAllowed"])

    def test_mock_verifier_wrong_lookup_or_no_lookup_cannot_pass(self):
        for effect in (lambda **_:True,
                       lambda **kw:kw["dnsfunc"](b"other.invalid."),
                       lambda **kw:(kw["dnsfunc"](QUERY),kw["dnsfunc"](QUERY))):
            fake=Mock()
            fake.DKIM.return_value.verify.side_effect=effect
            with patch.object(dkim,"library",return_value=fake):
                result=dkim.verify_fixture(signed_shape(),{QUERY:KEY})
            self.assertEqual(result["status"],"held")
            self.assertFalse(result["cryptographicDkimPassed"])

    def test_native_preflight_missing_dependency_blocks_without_key_generation(self):
        with patch.object(dkim,"library",side_effect=ImportError), \
             patch.object(preflight,"pair") as pair:
            result=preflight.run()
        self.assertEqual(result["status"],"blocked")
        self.assertEqual(result["checks"],{"dependencyAndFixture":False})
        self.assertFalse(result["productionReady"])
        pair.assert_not_called()
