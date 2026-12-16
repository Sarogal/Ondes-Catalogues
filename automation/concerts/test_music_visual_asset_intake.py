"""Synthetic local asset bridge regressions; no network or private writes."""
import copy
import io
import os
import unittest
from unittest.mock import Mock, patch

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

    def official_raster_inputs(self):
        args, _ = self.setup_inputs()
        args[1]["visualReferences"]["references"][0]["imageUrl"] = (
            "https://band.example.org/logo.png")
        refs = view.build(*args, today=DAY)["inventory"]["references"]
        return args, next(r for r in refs if r["artistSource"] == "concert")

    def test_acquisition_refuses_unqualified_sources_before_transport(self):
        args, ref = self.official_raster_inputs()
        fetch = Mock()
        for bad, authorized in ((dict(ref, artistReference="unlisted"), True),
                                (ref, False)):
            with self.assertRaises(ValueError):
                intake.acquire_official_raster(
                    *args, today=DAY, reference=bad,
                    private_use_authorized=authorized, fetch=fetch)
        for url in ("https://another.example/logo.png",
                    "https://band.example.org/logo.svg",
                    "https://band.example.org/logo.png?x=1"):
            args[1]["visualReferences"]["references"][0]["imageUrl"] = url
            with self.assertRaises(ValueError):
                intake.acquire_official_raster(
                    *args, today=DAY, reference=dict(ref, imageUrl=url),
                    private_use_authorized=True, fetch=fetch)
        args, ref = self.setup_inputs(kind="international")
        with self.assertRaises(ValueError):
            intake.acquire_official_raster(
                *args, today=DAY, reference=ref,
                private_use_authorized=True, fetch=fetch)
        fetch.assert_not_called()

    def test_acquisition_transport_failure_is_terminal(self):
        args, ref = self.official_raster_inputs()
        fetch = Mock(side_effect=TimeoutError("service held"))
        with self.assertRaises(TimeoutError):
            intake.acquire_official_raster(
                *args, today=DAY, reference=ref,
                private_use_authorized=True, fetch=fetch)
        fetch.assert_called_once_with(ref["sourcePage"], ref["imageUrl"])

    @unittest.skipUnless(Image is not None, "Pillow required for raster decode")
    def test_acquisition_returns_bound_bytes_only_to_private_caller(self):
        args, ref = self.official_raster_inputs()
        body = sample()
        fetch = Mock(return_value=("image/png", body))
        record, original = intake.acquire_official_raster(
            *args, today=DAY, reference=ref,
            private_use_authorized=True, fetch=fetch)
        fetch.assert_called_once_with(ref["sourcePage"], ref["imageUrl"])
        self.assertEqual(original, body)
        self.assertEqual(record, self.bind(args, ref, body=body))
        self.assertFalse(record["publicationAllowed"])


if __name__ == "__main__":
    unittest.main()
