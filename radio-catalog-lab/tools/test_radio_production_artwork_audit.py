import hashlib
import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from radio_production_artwork_audit import qualify


class ProductionArtworkAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        out = io.BytesIO()
        Image.new("RGB", (128, 128), "red").save(out, format="PNG")
        self.raw = out.getvalue()
        self.sha = hashlib.sha256(self.raw).hexdigest()
        self.path = self.root / (self.sha + ".png")
        self.path.write_bytes(self.raw)
        self.logo = {"sha256": self.sha, "asset_id": "sha256:" + self.sha,
                     "mime_type": "image/png", "width": 128, "height": 128,
                     "byte_size": len(self.raw), "url": "https://example.org/logo.png"}

    def doc(self, *logos):
        return {"stations": [{"go_station_id": str(i), "logo": logo}
                             for i, logo in enumerate(logos)]}

    def test_duplicate_objects_and_missing_logos(self):
        result = qualify(self.doc(self.logo, self.logo, None), self.root)
        self.assertEqual((result["reference_count"], result["distinct_count"],
                          result["missing_logo_count"]), (2, 1, 1))
        self.assertFalse(result["publication_allowed"])
        self.assertTrue(result["rights_review_required"])
        self.assertEqual(result["references"][0]["production_url"],
                         result["references"][1]["production_url"])

    def test_tamper(self):
        self.path.write_bytes(self.raw + b"x")
        with self.assertRaises(ValueError):
            qualify(self.doc(self.logo), self.root)

    def test_missing(self):
        self.path.unlink()
        with self.assertRaises(ValueError):
            qualify(self.doc(self.logo), self.root)

    def test_inconsistent_reference(self):
        with self.assertRaises(ValueError):
            qualify(self.doc(self.logo, dict(self.logo, width=129)), self.root)

    def test_invalid_asset_id(self):
        with self.assertRaises(ValueError):
            qualify(self.doc(dict(self.logo, asset_id="wrong")), self.root)

    def test_symlink(self):
        target = self.root / "other.png"
        self.path.rename(target)
        self.path.symlink_to(target)
        with self.assertRaises(ValueError):
            qualify(self.doc(self.logo), self.root)


if __name__ == "__main__":
    unittest.main()
