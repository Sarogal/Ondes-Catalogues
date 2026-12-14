"""Closed-form, safe OSM data transport queries; never arbitrary OverpassQL."""
import math
import unittest
from urllib.parse import parse_qs, urlsplit

from automation.concerts import osm_read_only_fallback as api
from automation.concerts import independent_named_site_geo as geo


class ReadOnlyOsmQueryTests(unittest.TestCase):
    def test_single_named_feature_has_fixed_read_only_query(self):
        for kind in ("node", "way"):
            for format_ in ("xml", "json"):
                url = api.element(kind, "912345678", fmt=format_)
                self.assertEqual(urlsplit(url).scheme, "https")
                self.assertEqual(urlsplit(url).hostname,
                                 "overpass.private.coffee")
                data = parse_qs(urlsplit(url).query)["data"][0]
                self.assertEqual(data,
                    "[out:" + format_ + "][timeout:12];" +
                    kind + "(912345678);out body;")
                self.assertNotIn("http", data)

    def test_untrusted_osm_expression_or_wrong_kind_rejected_before_network(self):
        for kind, ident in (
            ("node", "0"), ("node", "-1"), ("node", "9123);out;node(1"),
            ("node", "912345678\n"), ("node", "912345678" * 4),
            ("relation", "912345678"), ("way", "1.2"),
            ("way", "http://unsafe.invalid"),
        ):
            with self.subTest(kind=kind, ident=ident):
                with self.assertRaises(ValueError):
                    api.element(kind, ident)

    def test_small_french_bbox_no_user_query_code(self):
        url = api.nearby(47.39435, 0.68690, 47.39565, 0.68910)
        q = parse_qs(urlsplit(url).query)["data"][0]
        self.assertIn("node(47.394350,0.686900,47.395650,0.689100)", q)
        self.assertIn("way(47.394350,0.686900,47.395650,0.689100)", q)
        self.assertIn("(._;>;);out body;", q)
        self.assertNotIn("https", q)

    def test_named_filter_keeps_geometry_without_interpolating_candidate(self):
        url=api.nearby(47.39435,0.68690,47.39565,0.68910,named_only=True)
        query=parse_qs(urlsplit(url).query)["data"][0]
        self.assertIn('node["name"](47.394350,0.686900,47.395650,0.689100)',query)
        self.assertIn('way["name"](47.394350,0.686900,47.395650,0.689100)',query)
        self.assertIn("(._;>;);out body;",query)
        with self.assertRaises(ValueError):
            api.nearby(47.39435,0.68690,47.39565,0.68910,named_only="yes")

    def test_invalid_successful_responses_fall_back_to_valid_osm(self):
        site={"name":"Salle Exemple","city":"Tours","postalCode":"37000",
              "address":"1 Rue des Lilas"}
        xml=('<osm version="0.6"><node id="123" lat="47.395" lon="0.688">'
             '<tag k="name" v="Salle Exemple"/>'
             '<tag k="addr:street" v="Rue des Lilas"/>'
             '<tag k="addr:housenumber" v="1"/></node></osm>')
        for invalid in ("<!DOCTYPE html><html>Blocked</html>",
                        "<osm version='0.6'><remark>runtime error</remark></osm>",
                        "<osm version='0.6'><node>",
                        "<html>Service unavailable</html>",
                        "<!DOCTYPE osm [<!ENTITY x 'unsafe'>]><osm version='0.6'/>"):
            with self.subTest(invalid=invalid):
                calls=[]
                def fetch(url,cap):
                    calls.append(url)
                    return (invalid if len(calls)<3 else xml),url
                result=geo._osm_map(site,(47.395,0.688),fetch)
                self.assertEqual(result,("https://www.openstreetmap.org/node/123",
                                         47.395,0.688,"named-site-point"))
                self.assertEqual(len(calls),3)
                self.assertTrue(calls[0].startswith(geo.OSM_MAP+"?"))
                self.assertTrue(calls[1].startswith(api.ENDPOINT+"?"))
                self.assertTrue(calls[2].startswith(api.ALTERNATE_ENDPOINT+"?"))

    def test_valid_empty_or_contradictory_collection_never_triggers_fallback(self):
        site={"name":"Salle Exemple","city":"Tours","postalCode":"37000",
              "address":"1 Rue des Lilas"}
        for xml in ('<osm version="0.6"/>',
                    '<osm version="0.6"><node id="123" lat="47.395" lon="0.688">'
                    '<tag k="name" v="Salle Exemple"/><tag k="addr:city" v="Paris"/>'
                    '</node></osm>'):
            calls=[]
            def fetch(url,cap):
                calls.append(url)
                return xml,url
            with self.assertRaises(geo.NamedFeatureHeld):
                geo._osm_map(site,(47.395,0.688),fetch)
            self.assertEqual(len(calls),1)

    def test_all_invalid_osm_transports_remain_held_and_bounded(self):
        site={"name":"Salle Exemple","city":"Tours","postalCode":"37000",
              "address":"1 Rue des Lilas"}
        calls=[]
        def fetch(url,cap):
            calls.append(url)
            return "<html>HTTP 200 challenge</html>",url
        with self.assertRaisesRegex(ValueError,"OSM map unavailable or unsafe"):
            geo._osm_map(site,(47.395,0.688),fetch)
        self.assertEqual(len(calls),1+len(api.ENDPOINTS))

    def test_large_foreign_inverted_or_nonfinite_bbox_fails(self):
        invalid = (
            (47, 0, 50, 1),
            (47, 0, 47, 0.001),
            (47, 0.001, 47.001, -0.01),
            (55, 0, 55.001, 0.01),
            (47, math.inf, 47.001, 0.01),
            (47, 0, 47.012, 0.01),
        )
        for bounds in invalid:
            with self.subTest(bounds=bounds):
                with self.assertRaises(ValueError):
                    api.nearby(*bounds)


if __name__ == "__main__":
    unittest.main()
