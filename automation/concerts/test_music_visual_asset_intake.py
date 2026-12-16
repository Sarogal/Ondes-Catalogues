"""Synthetic local asset bridge regressions; no network or private writes."""
import copy
import io
import os
import unittest
from unittest.mock import patch

import music_visual_asset_intake as intake
import music_visual_library_view as view
from test_music_visual_library_view import DAY, Q, fixtures

try:
    from PIL import Image, ImageDraw
except ImportError:
    if os.environ.get("GO_REAL_POSTER_OCR") == "1":
        raise
    Image = None


def sample():
    image = Image.new("RGB", (110, 80), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((12, 12, 22, 65), fill="black")
    draw.rectangle((12, 12, 90, 22), fill="black")
    draw.rectangle((80, 12, 90, 65), fill="black")
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


class VisualAssetIntakeTests(unittest.TestCase):
    def setup_inputs(self, *, kind="concert"):
        args = fixtures()
        refs = view.build(*args, today=DAY)["inventory"]["references"]
        reference = next(r for r in refs if r["artistSource"] == kind)
        return args, reference

    def bind(self, args, default_reference, **changes):
        options = dict(today=DAY, reference=default_reference,
                       actual_url=default_reference["imageUrl"], mime="image/png",
                       body=b"invalid", private_use_authorized=True)
        options.update(changes)
        return intake.bind(*args, **options)

    def test_unregistered_source_or_unauthorized_processing_rejected(self):
        args, ref = self.setup_inputs()
        for change in ({"private_use_authorized": False},
                       {"actual_url": "https://other.example/logo.png"},
                       {"reference": dict(ref, imageUrl="https://other.example/logo.png")},
                       {"reference": dict(ref, artistReference="unlisted")}):
            with self.subTest(change=change), patch.object(intake.raster, "fingerprint") as decode:
                with self.assertRaises(ValueError):
                    self.bind(args, ref, **change)
                decode.assert_not_called()

    def test_removed_source_or_revoked_group_rejected_before_decode(self):
        args, ref = self.setup_inputs()
        args[0]["artists"]["band"]["officialSourceUrls"] = []
        with patch.object(intake.raster, "fingerprint") as decode:
            with self.assertRaises(ValueError):
                self.bind(args, ref)
            args, ref = self.setup_inputs(kind="international")
            args[3]["admissions"]["artists"].pop(Q)
            with self.assertRaises(ValueError):
                self.bind(args, ref)
            decode.assert_not_called()

    @unittest.skipUnless(Image is not None, "Pillow required for raster decode")
    def test_bind_current_reference_and_compute_real_fingerprint(self):
        import hashlib
        args, ref = self.setup_inputs()
        previous = copy.deepcopy(args)
        body = sample()
        result = self.bind(args, ref, body=body)
        self.assertEqual(result["fingerprint"]["sha256"],
                         hashlib.sha256(body).hexdigest())
        self.assertEqual(result["byteCount"], len(body))
        self.assertEqual(result["reference"], ref)
        self.assertEqual(args, previous)
        self.assertTrue(result["reviewOnly"])
        for flag in ("rightsClearedByIntake", "artistIdentityVerified",
                     "recognitionAllowed", "publicationAllowed",
                     "eventPublicationAllowed"):
            self.assertFalse(result[flag])

    @unittest.skipUnless(Image is not None, "Pillow required for raster decode")
    def test_known_hash_mismatch_and_invalid_raster_rejected(self):
        args, ref = self.setup_inputs()
        args[1]["visualReferences"]["references"][0]["sha256"] = "a"*64
        ref = dict(ref, sha256="a"*64)
        with self.assertRaises(ValueError):
            self.bind(args, ref, body=sample())
        args, ref = self.setup_inputs()
        with self.assertRaises(ValueError):
            self.bind(args, ref, body=b"not an image")


if __name__ == "__main__":
    unittest.main()
