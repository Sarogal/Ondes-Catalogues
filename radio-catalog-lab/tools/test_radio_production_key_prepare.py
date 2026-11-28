import base64
import os
import tempfile
import unittest
from pathlib import Path
from cryptography.hazmat.primitives.serialization import load_pem_private_key,Encoding,PublicFormat
from radio_production_key_prepare import prepare_material,save_new_backup,ensure_backup_destination

PASSWORD = b"ephemeral regression test password"


class ProductionKeyPreparationTests(unittest.TestCase):
    def test_encrypted_backup_roundtrip(self):
        blob,pin=prepare_material(PASSWORD)
        self.assertTrue(blob.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----"))
        key=load_pem_private_key(blob,password=PASSWORD)
        raw=key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
        self.assertEqual(base64.b64encode(raw).decode(),pin["public_key_base64"])
        self.assertFalse(pin["production_enabled"])
        self.assertFalse(pin["publication_allowed"])
        with self.assertRaises(ValueError):
            load_pem_private_key(blob,password=b"wrong")

    def test_short_password(self):
        with self.assertRaises(ValueError):
            prepare_material(b"short")

    def test_new_backup_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"backup.pem"
            blob,_=prepare_material(PASSWORD)
            save_new_backup(path,blob)
            self.assertEqual(path.read_bytes(),blob)
            with self.assertRaises(ValueError):
                save_new_backup(path,b"wrong")
            if os.name!="nt":
                self.assertEqual(path.stat().st_mode & 0o777,0o600)

    def test_git_worktree_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/".git").mkdir()
            (root/"backup").mkdir()
            with self.assertRaisesRegex(ValueError,"outside"):
                ensure_backup_destination(root/"backup"/"key.pem")

    def test_relative_destination_refused(self):
        with self.assertRaises(ValueError):
            ensure_backup_destination(Path("backup.pem"))
