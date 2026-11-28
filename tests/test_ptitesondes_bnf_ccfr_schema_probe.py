import unittest
from io import BytesIO
from unittest.mock import patch

from ptitesondes_bnf_ccfr_schema_probe import fetch_export, inspect_schema, URL


class CCFrSchemaProbeTests(unittest.TestCase):
    def test_schema_counts_never_emit_record_values(self):
        raw = b'<collection><library><name>PRIVATE NAME</name><street>PRIVATE STREET</street></library><library><name>OTHER</name></library></collection>'
        result = inspect_schema(raw)
        self.assertEqual(result["schema_paths"]["collection/library"], 2)
        self.assertEqual(result["schema_paths"]["collection/library/name"], 2)
        self.assertNotIn("PRIVATE", str(result))
        self.assertFalse(result["publication_ready"])
        self.assertEqual(result["public_writes"], 0)

    def test_reject_unsafe_malformed_and_overbudget(self):
        for raw in (b'<!DOCTYPE root [<!ENTITY e "x">]><root>&e;</root>',
                    b'<root>\x00</root>', b'<root>', b'<r>' * 41 + b'</r>' * 41):
            with self.subTest(raw=raw[:20]), self.assertRaises((ValueError, SyntaxError)):
                inspect_schema(raw)
        with patch("ptitesondes_bnf_ccfr_schema_probe.MAX_NODES", 2):
            with self.assertRaises(ValueError):
                inspect_schema(b'<r><a/><b/></r>')

    def test_fixed_url_and_bounded_response(self):
        class Response(BytesIO):
            status = 200
            def geturl(self):
                return URL
        def read(req, timeout):
            self.assertEqual(req.full_url, URL)
            self.assertEqual(timeout, 60)
            return Response(b'<root/>')
        self.assertEqual(fetch_export(read), b'<root/>')
        with patch("ptitesondes_bnf_ccfr_schema_probe.MAX_BYTES", 3):
            with self.assertRaises(ValueError):
                fetch_export(read)
