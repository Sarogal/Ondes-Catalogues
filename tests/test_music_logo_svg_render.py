"""Offline SVG subset, hostile markup refusal, and real renderer tests."""
import hashlib
import os
import shutil
import unittest

from scripts import music_logo_svg_render as svg

GOOD = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50"><path fill="#123456" d="M5 5 H95 V12 H15 V45 H5 Z"/></svg>'
READY = shutil.which("rsvg-convert") is not None
if os.environ.get("GO_REAL_POSTER_OCR") == "1" and not READY:
    raise RuntimeError("Dedicated SVG renderer is required")


class SvgLogoTests(unittest.TestCase):
    def test_sanitized_geometry_and_aspect(self):
        clean, size = svg.sanitize(GOOD)
        self.assertEqual(size, (512, 256))
        self.assertIn(b"viewBox", clean)
        self.assertNotIn(b"xmlns:", clean)

    def test_external_resources_and_active_markup_refused(self):
        for extra in (
            b'<image href="https://example.org/a.png"/>',
            b'<use href="#x"/>', b'<script>bad</script>',
            b'<style>path { fill:red }</style>',
            b'<path d="M0 0 L1 1" fill="url(https://example.org/a)"/>',
            b'<g onclick="bad"/>', b'<text>hello</text>',
            b'<g transform="scale(1e999)"/>',
        ):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                svg.sanitize(GOOD.replace(b'</svg>', extra+b'</svg>'))

    def test_xml_and_complexity_limits(self):
        for body in (
            b'<!DOCTYPE svg [<!ENTITY x "x">]>'+GOOD,
            GOOD.replace(b'100 50', b'100 0'),
            GOOD.replace(b'100 50', b'1000000 50'),
            GOOD.replace(b'</svg>', b'<g/>'*1025+b'</svg>'),
            b'x'*(svg.MAX_BYTES+1),
        ):
            with self.subTest(size=len(body)), self.assertRaises(ValueError):
                svg.sanitize(body)

    @unittest.skipUnless(READY, "librsvg required for real rendering")
    def test_real_render_keeps_original_and_derivative_hashes_distinct(self):
        record, png = svg.render(GOOD)
        self.assertEqual(record["sourceSha256"], hashlib.sha256(GOOD).hexdigest())
        self.assertEqual(record["fingerprint"]["sha256"], hashlib.sha256(png).hexdigest())
        self.assertNotEqual(record["sourceSha256"], record["fingerprint"]["sha256"])
        self.assertTrue(record["reviewOnly"])
        self.assertFalse(record["publicationAllowed"])
