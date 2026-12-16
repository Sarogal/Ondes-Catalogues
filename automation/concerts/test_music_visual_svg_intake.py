"""SVG acquisition, original bytes and committed private storage."""
import hashlib
import shutil
import unittest
from unittest.mock import Mock

import music_visual_svg_intake as svg
import music_visual_asset_intake as intake
import music_visual_asset_storage as storage
import music_visual_commons_raster as commons
import music_visual_library_view as view
from test_music_visual_library_view import DAY, Q, fixtures
from test_music_visual_asset_storage import VisualAssetStorageTests as GitFixture
from test_music_visual_asset_intake import Image

GOOD = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50"><path fill="#123456" d="M5 5 H95 V12 H15 V45 H5 Z"/></svg>'
READY = Image is not None and shutil.which("rsvg-convert") is not None


def inputs(kind):
    args = fixtures()
    ref = next(r for r in view.build(*args, today=DAY)
               ["inventory"]["references"] if r["artistSource"] == kind)
    return args, ref


class SvgIntakeTests(unittest.TestCase):
    def test_inactive_reference_and_no_authorization_before_fetch(self):
        args, ref = inputs("international")
        fetch = Mock()
        with self.assertRaises(ValueError):
            svg.acquire(*args, today=DAY, reference=ref,
                        private_use_authorized=False, fetch=fetch)
        args[3]["admissions"]["artists"].pop(Q)
        with self.assertRaises(ValueError):
            svg.acquire(*args, today=DAY, reference=ref,
                        private_use_authorized=True, fetch=fetch)
        fetch.assert_not_called()

    def test_svg_transport_rejects_raster_response_and_cross_origin(self):
        args, ref = inputs("concert")
        fetch = Mock(return_value=("image/png", b"invalid"))
        with self.assertRaises(ValueError):
            svg.acquire(*args, today=DAY, reference=ref,
                        private_use_authorized=True, fetch=fetch)
        fetch.assert_called_once_with(ref["sourcePage"], ref["imageUrl"])
        fetch.reset_mock()
        args[1]["visualReferences"]["references"][0]["imageUrl"] = "https://other.example.org/logo.svg"
        ref = dict(ref, imageUrl="https://other.example.org/logo.svg")
        with self.assertRaises(ValueError):
            svg.acquire(*args, today=DAY, reference=ref,
                        private_use_authorized=True, fetch=fetch)
        fetch.assert_not_called()

    @unittest.skipUnless(READY, "Pillow and librsvg required")
    def test_both_sources_preserve_svg_and_separate_hashes(self):
        for kind in ("concert", "international"):
            args, ref = inputs(kind)
            fetch = Mock(return_value=(intake.SVG_MIME, GOOD))
            rec, body = svg.acquire(*args, today=DAY, reference=ref,
                                    private_use_authorized=True, fetch=fetch)
            self.assertEqual(body, GOOD)
            self.assertEqual(rec["sourceSha256"], hashlib.sha256(GOOD).hexdigest())
            self.assertNotEqual(rec["sourceSha256"], rec["fingerprint"]["sha256"])
            self.assertEqual(rec["reference"], ref)
            if kind == "international":
                fetch.assert_called_once_with(commons.UPLOAD, commons.original_url(ref, svg=True))

    @unittest.skipUnless(READY, "Pillow and librsvg required")
    def test_svg_original_hash_and_storage_readback(self):
        fixture = GitFixture()
        fixture.setUp()
        try:
            args, ref = inputs("concert")
            original_sha = hashlib.sha256(GOOD).hexdigest()
            args[1]["visualReferences"]["references"][0]["sha256"] = original_sha
            ref = dict(ref, sha256=original_sha)
            options = dict(today=DAY, reference=ref, private_use_authorized=True)
            result = storage.prepare(fixture.repo, fixture.base, *args,
                actual_url=ref["imageUrl"], mime=intake.SVG_MIME, body=GOOD,
                mode="write", **options)
            self.assertTrue(result["written"])
            fixture.commit()
            rec, body = storage.load_active(fixture.repo, fixture.base, *args, **options)
            self.assertEqual(body, GOOD)
            self.assertEqual(rec["sourceSha256"], original_sha)
            self.assertFalse(rec["publicationAllowed"])
            self.assertFalse(storage.prepare(fixture.repo, fixture.base, *args,
                actual_url=ref["imageUrl"], mime=intake.SVG_MIME, body=GOOD,
                mode="write", **options)["changed"])
        finally:
            fixture.doCleanups()
