import unittest
from unittest.mock import Mock
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from radio_daily_v9_generator import digest,encode
from radio_daily_baseline_verify import strict_json
from radio_production_initial_signer import sign_initial,encrypted_key_loader
import test_radio_production_local_publication as fixtures

class ProductionInitialSignerTests(unittest.TestCase):
    def setUp(self):
        fixtures.ProductionLocalPublicationTests.setUp(self)
        self.rights=encode(dict(schema_version=1,candidate_sha256=digest(self.body),reviewer="synthetic test only",records=[]))
        self.args=dict(reviewed_commit="a"*40,source_sha="b"*64,approved_sha=digest(self.body),
             approved_rights_sha=digest(self.rights),public_key=self.anchor["public_key"],key_id=self.anchor["key_id"])
        self.marker=dict(schema_version=1,reviewed_commit=self.args["reviewed_commit"],source_sha256=self.args["source_sha"],
             candidate_sha256=self.args["approved_sha"],rights_sha256=self.args["approved_rights_sha"],
             key_fingerprint=digest(self.key.public_key().public_bytes_raw()),authorize_initial_production=True)
        self.load=Mock(return_value=self.key)
    def sign(self,**kwargs):
        args=dict(authorization=self.args,load_key=self.load,expected_sequence=10,published_at=self.doc["generated_at"])
        args.update(kwargs)
        return sign_initial(self.body,self.rights,self.marker,**args)
    def test_verified_signature(self):
        pointer,receipt=self.sign()
        self.assertEqual(strict_json(pointer)["content_sha256"],digest(self.body))
        self.assertTrue(receipt["signature_verified"])
        self.assertFalse(receipt["publication_performed"])
        self.load.assert_called_once()
    def test_unapproved_marker_never_loads_key(self):
        self.marker["authorize_initial_production"]=False
        with self.assertRaisesRegex(ValueError,"authorization"):
            self.sign()
        self.load.assert_not_called()
    def test_changed_rights_never_loads_key(self):
        self.rights+=b" "
        with self.assertRaisesRegex(ValueError,"rights review bytes"):
            self.sign()
        self.load.assert_not_called()
    def test_wrong_sequence_never_loads_key(self):
        with self.assertRaisesRegex(ValueError,"sequence"):
            self.sign(expected_sequence=11)
        self.load.assert_not_called()
    def test_wrong_key_rejected(self):
        self.load.return_value=Ed25519PrivateKey.generate()
        with self.assertRaisesRegex(ValueError,"private key"):
            self.sign()
    def test_unreviewed_timestamp_never_loads_key(self):
        with self.assertRaisesRegex(ValueError,"timestamp"):
            self.sign(published_at="2026-12-01T00:00:00Z")
        self.load.assert_not_called()
    def test_plaintext_key_rejected(self):
        with self.assertRaisesRegex(ValueError,"encrypted PKCS8"):
            encrypted_key_loader(b"-----BEGIN PRIVATE KEY-----",b"test")
