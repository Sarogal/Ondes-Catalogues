import base64
import unittest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from radio_daily_baseline_verify import PUBLIC_KEY, strict_json
from radio_daily_v9_generator import digest, encode
from radio_production_trust import validate_public_pin, verify_release
from radio_production_artwork_audit import PRODUCTION_BASE
from test_radio_daily_baseline_selection import signed
from test_radio_daily_repair_plan import fixture
from test_radio_production_seed import descriptor, BAD, GOOD


class ProductionTrustTests(unittest.TestCase):
    def setUp(self):
        self.doc = strict_json(fixture()[0])
        self.doc["release_sequence"] = 10
        for s in self.doc["stations"]:
            s["logo"] = None
        self.key = Ed25519PrivateKey.generate()
        raw = self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.public = base64.b64encode(raw).decode()
        self.kid = "radio-prod-" + digest(raw)[:24]

    def verify(self, doc=None, **kwargs):
        p, b = signed(self.doc if doc is None else doc, self.key, self.kid)
        return verify_release(p,b,public_key=self.public,key_id=self.kid,
                              expected_sha=digest(b),expected_sequence=strict_json(b)["release_sequence"],**kwargs)

    def test_valid_signed_release(self):
        result = self.verify()
        self.assertTrue(result["signature_verified"])
        self.assertFalse(result["publication_allowed"])
        self.assertFalse(result["deployment_verified"])

    def test_test_key_renaming_rejected(self):
        kid = "radio-prod-" + digest(base64.b64decode(PUBLIC_KEY))[:24]
        with self.assertRaisesRegex(ValueError,"cannot become production"):
            validate_public_pin(PUBLIC_KEY,kid)

    def test_wrong_fingerprint(self):
        with self.assertRaisesRegex(ValueError,"fingerprint mismatch"):
            validate_public_pin(self.public,"radio-prod-"+"0"*24)

    def test_wrong_length(self):
        with self.assertRaises(ValueError):
            validate_public_pin(base64.b64encode(b"x"*31).decode(),self.kid)

    def test_rollback(self):
        with self.assertRaisesRegex(ValueError,"rollback"):
            self.verify(previous=(11,"0"*64))

    def test_equivocation(self):
        with self.assertRaisesRegex(ValueError,"equivocation"):
            self.verify(previous=(10,"0"*64))

    def test_identical_accepted_release(self):
        self.verify(previous=(10,digest(encode(self.doc))))

    def test_tampered_body(self):
        p,b = signed(self.doc,self.key,self.kid)
        with self.assertRaises(ValueError):
            verify_release(p,b+b" ",public_key=self.public,key_id=self.kid,
                           expected_sha=digest(b),expected_sequence=10)

    def test_wrong_signing_key(self):
        p,b = signed(self.doc,Ed25519PrivateKey.generate(),self.kid)
        with self.assertRaises(InvalidSignature):
            verify_release(p,b,public_key=self.public,key_id=self.kid,
                           expected_sha=digest(b),expected_sequence=10)

    def test_historical_logo_url_rejected(self):
        self.doc["stations"][0]["logo"] = descriptor(GOOD)
        with self.assertRaisesRegex(ValueError,"artwork namespace"):
            self.verify()

    def test_bad_logo_rejected_even_at_production_url(self):
        self.doc["stations"][0]["logo"] = descriptor(BAD)
        self.doc["stations"][0]["logo"]["url"] = PRODUCTION_BASE+BAD+".png"
        with self.assertRaisesRegex(ValueError,"negative evidence"):
            self.verify()

    def test_correct_logo_namespace(self):
        self.doc["stations"][0]["logo"] = descriptor(GOOD)
        self.doc["stations"][0]["logo"]["url"] = PRODUCTION_BASE+GOOD+".png"
        self.verify()
