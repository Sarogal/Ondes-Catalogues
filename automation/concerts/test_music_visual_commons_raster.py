"""Offline canonical Commons resolution and acquisition tests."""
import hashlib
import unittest
from unittest.mock import Mock

import music_visual_commons_raster as commons
import music_visual_library_view as view
from test_music_visual_library_view import DAY, Q, fixtures
from test_music_visual_asset_intake import Image, sample


class CommonsRasterTests(unittest.TestCase):
    def inputs(self, filename="Group_logo.png"):
        args = fixtures()
        args[2]["reports"][DAY.isoformat()]["logoFileHints"][0]["commonsFilenames"] = [filename]
        ref = next(r for r in view.build(*args, today=DAY)
                   ["inventory"]["references"] if r["artistSource"] == "international")
        return args, ref

    def test_exact_filename_hash_and_space_normalization(self):
        for name in ("Group_logo.png", "Group logo.png"):
            args, ref = self.inputs(name)
            digest = hashlib.md5(b"Group_logo.png", usedforsecurity=False).hexdigest()
            self.assertEqual(commons.original_url(ref), commons.UPLOAD +
                             digest[0] + "/" + digest[:2] + "/Group_logo.png")

    def test_refuse_arbitrary_hosts_paths_and_svg(self):
        args, ref = self.inputs()
        for url in ("https://other.example/Group_logo.png",
                    commons.PREFIX + "Group%2Flogo.png",
                    commons.PREFIX + "Group_logo.svg",
                    commons.PREFIX + "group_logo.png",
                    commons.PREFIX + "Group_logo.png?x=1"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                commons.original_url(dict(ref, imageUrl=url))

    def test_revoked_group_and_no_authorization_before_network(self):
        args, ref = self.inputs()
        fetch = Mock()
        with self.assertRaises(ValueError):
            commons.acquire(*args, today=DAY, reference=ref,
                            private_use_authorized=False, fetch=fetch)
        args[3]["admissions"]["artists"].pop(Q)
        with self.assertRaises(ValueError):
            commons.acquire(*args, today=DAY, reference=ref,
                            private_use_authorized=True, fetch=fetch)
        fetch.assert_not_called()

    def test_transport_failure_not_retried(self):
        args, ref = self.inputs()
        fetch = Mock(side_effect=TimeoutError("held"))
        with self.assertRaises(TimeoutError):
            commons.acquire(*args, today=DAY, reference=ref,
                            private_use_authorized=True, fetch=fetch)
        fetch.assert_called_once_with(commons.UPLOAD, commons.original_url(ref))

    @unittest.skipUnless(Image is not None, "Pillow required for raster decode")
    def test_acquire_preserves_original_reference_and_bytes(self):
        args, ref = self.inputs()
        body = sample()
        fetch = Mock(return_value=("image/png", body))
        record, original = commons.acquire(*args, today=DAY, reference=ref,
                                            private_use_authorized=True, fetch=fetch)
        self.assertEqual(original, body)
        self.assertEqual(record["reference"], ref)
        self.assertEqual(record["fingerprint"]["sha256"], hashlib.sha256(body).hexdigest())
        self.assertFalse(record["publicationAllowed"])
        fetch.assert_called_once_with(commons.UPLOAD, commons.original_url(ref))
