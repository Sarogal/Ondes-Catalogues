import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from official_admin_communes import (
    HOST, fetch_admin_communes, search_url, search_url_from_existing,
    verified_commune,
)


def feature(name="Colonne", code="39161", dep="39",
            lon=5.5577, lat=46.8832):
    return {"type": "Feature", "properties": {
                "nom": name, "code": code, "codeDepartement": dep},
            "geometry": {"type": "Point", "coordinates": [lon, lat]}}


def response(*items):
    return {"type": "FeatureCollection", "features": list(items)}


class AdminCommuneTests(unittest.TestCase):
    def test_unique_current_city_only_review_never_falls_back(self):
        from official_admin_communes import verified_unique_current_commune
        item = feature()
        item["properties"]["departement"] = {"code": "39", "nom": "Jura"}
        calls = []
        def reader(url):
            calls.append(url)
            self.assertEqual(url, search_url("Colonne"))
            return response(item, feature(name="Colombes", code="92025", dep="92"))
        got = verified_unique_current_commune("Colonne", None, reader)
        self.assertEqual(calls, [search_url("Colonne")])
        self.assertEqual(got["codeInsee"], "39161")
        self.assertEqual(got["geoPrecision"], "commune")
        self.assertFalse(got["publication_authorized"])
        self.assertNotIn("postalCode", got)
        self.assertEqual(verified_unique_current_commune("Colonne", "39", reader), got)
        for payload in (
            response(),
            response(feature(name="Colombes")),
            response(item, item),
            response(item, feature(code="69001", dep="69")),
            response(item, feature(code="bad")),
            response(item, None),
            response(feature()),
            response(dict(item, properties=dict(item["properties"], code="75001"))),
            response(dict(item, properties=dict(item["properties"], chefLieu="39162"))),
            response(dict(item, properties=dict(item["properties"], type="commune-deleguee"))),
            response(dict(item, properties=dict(item["properties"], departement={"code": "75", "nom": "Paris"}))),
            response(dict(item, geometry={"type": "Point", "coordinates": [0, 0]})),
            response(dict(item, geometry={"type": "Point", "coordinates": [float("nan"), 46]})),
            response(*[item] * 51),
        ):
            calls.clear()
            def invalid_reader(url):
                calls.append(url)
                return payload
            self.assertIsNone(verified_unique_current_commune("Colonne", "39", invalid_reader))
            self.assertEqual(calls, [search_url("Colonne")])
        self.assertIsNone(verified_unique_current_commune("Colonne", "75", reader))
        self.assertIsNone(verified_unique_current_commune("Colonne", "Jura",
                            lambda _: self.fail("Invalid signed department")))
        self.assertIsNone(verified_unique_current_commune("https://127.0.0.1", None,
                            lambda _: self.fail("Unsafe city")))
        for code, dep in (("2A004", "2A"), ("97502", "975"), ("20001", "20")):
            outside = feature(code=code, dep=dep)
            outside["properties"]["departement"] = {"code": dep, "nom": "Other"}
            self.assertIsNone(verified_unique_current_commune(
                "Colonne", None, lambda _: response(outside)))

    def test_fixed_canonical_api_search_with_zone_overseas(self):
        url = search_url("Colonne")
        self.assertTrue(url.startswith("https://geo.api.gouv.fr/communes?"))
        self.assertIn("nom=Colonne", url)
        self.assertIn("zone=metro%2Cdrom%2Ccom", url)
        self.assertEqual(search_url_from_existing(url), url)
        for city in ("https://127.0.0.1", "Colonne?admin=yes",
                     "Colonne&evil=1", "../Colonne", "Colonne#x",
                     "A" * 120):
            with self.subTest(city=city):
                with self.assertRaises(ValueError):
                    search_url(city)

    def test_fixed_host_rejects_extra_queries_and_userinfo(self):
        url = search_url("Colonne")
        for candidate in (
            url + "&remote=http://127.0.0.1",
            url.replace("geo.api.gouv.fr", "geo.api.gouv.fr.evil.test"),
            url.replace("https://", "http://"),
            url + "&nom=Other",
            url + "#frag",
        ):
            with self.subTest(candidate=candidate):
                with self.assertRaises(ValueError):
                    search_url_from_existing(candidate)

    def test_one_exact_commune_and_department_accepted(self):
        data = response(feature())
        calls = []
        def reader(url):
            calls.append(url)
            return data
        got = verified_commune("Colonne", "39", reader)
        self.assertEqual(len(calls), 1)
        self.assertEqual(got["codeInsee"], "39161")
        self.assertEqual((got["lat"], got["lon"]), (46.8832, 5.5577))
        self.assertEqual(got["geoPrecision"], "commune")
        self.assertEqual(got["markerMeaning"], "centre_indicatif_de_commune")
        self.assertEqual(got["geoSource"], calls[0])

    def test_official_department_label_resolves_homonymous_towns(self):
        items = [
            {**feature("Sainte-Hélène", "33417", "33"),
             "properties": {"nom": "Sainte-Hélène", "code": "33417",
                            "codeDepartement": "33",
                            "departement": {"code": "33", "nom": "Gironde"}}},
            {**feature("Sainte-Hélène", "56220", "56"),
             "properties": {"nom": "Sainte-Hélène", "code": "56220",
                            "codeDepartement": "56",
                            "departement": {"code": "56", "nom": "Morbihan"}}},
        ]
        data = response(*items)
        self.assertIsNone(verified_commune(
            "Sainte-Hélène", None, lambda _: data))
        chosen = verified_commune(
            "Sainte-Hélène", None, lambda _: data, department_label="Gironde")
        self.assertEqual(chosen["codeInsee"], "33417")
        self.assertIsNone(verified_commune(
            "Sainte-Hélène", "56", lambda _: data, department_label="Gironde"))
        self.assertIsNone(verified_commune(
            "Sainte-Hélène", None, lambda _: data, department_label="Paris"))
        self.assertIsNone(verified_commune(
            "Sainte-Hélène", None, lambda _: response(feature(
                "Sainte-Hélène", "33417", "33")), department_label="Gironde"))

    def test_corsica_and_overseas_allowed_without_mainland_bbox(self):
        for name, code, dep, lon, lat in (
            ("Ajaccio", "2A004", "2A", 8.7386, 41.9220),
            ("Saint-Pierre", "97502", "975", -56.17, 46.78),
            ("Papeete", "98735", "987", -149.56, -17.53),
        ):
            with self.subTest(city=name):
                hit = verified_commune(
                    name, dep,
                    lambda _: response(feature(name, code, dep, lon, lat)))
                self.assertIsNotNone(hit)
                self.assertEqual(hit["city"], name)

    def test_homonyms_and_wrong_department_are_never_guessed(self):
        duplicate = response(feature(), feature(code="39162", dep="69"))
        self.assertIsNone(verified_commune("Colonne", None, lambda _: duplicate))
        self.assertIsNone(verified_commune("Colonne", "75",
                                            lambda _: response(feature())))
        got = verified_commune("Colonne", "39", lambda _: duplicate)
        self.assertEqual(got["codeInsee"], "39161")
        # A label is not a code; the duplicate result remains ambiguous.
        self.assertIsNone(verified_commune("Colonne", "Jura",
                                            lambda _: duplicate))
        # A mismatched signed département LABEL is not silently discarded,
        # even when the national catalogue returns one exact homonym.
        self.assertIsNone(verified_commune("Colonne", "Jura",
                                            lambda _: response(feature())))

    def test_reject_nonexact_or_unbounded_untrusted_responses(self):
        variants = [
            response(feature(name="Colombes")),
            response(feature(code="nonsense")),
            response(feature(lon=float("nan"))),
            response(feature(lat=90.1)),
            response(feature(lon=0, lat=0)),
            response(feature(lon=True)),
            response(*[feature() for _ in range(51)]),
            {"features": [feature()]},
            [],
        ]
        for raw in variants:
            with self.subTest(raw=str(raw)[:30]):
                self.assertIsNone(verified_commune(
                    "Colonne", "39", lambda _: raw))

    def test_delegated_commune_fallback_is_exact_and_bounded(self):
        original = feature("Village Ancien", "39161", "39")
        delegated = {**original, "properties": {
            **original["properties"], "type": "commune-deleguee",
            "chefLieu": "39162"}}
        calls = []
        def reader(url):
            calls.append(url)
            return response(delegated) if "communes_associees_deleguees?" in url else response()
        got = verified_commune("Village Ancien", "39", reader)
        self.assertEqual(got["city"], "Village Ancien")
        self.assertEqual(got["codeInsee"], "39161")
        self.assertEqual(got["geoPrecision"], "commune")
        self.assertEqual(got["geoSource"], search_url("Village Ancien", delegated=True))
        self.assertEqual(search_url_from_existing(calls[1]), calls[1])
        self.assertEqual(len(calls), 2)
        self.assertIsNone(verified_commune("Village Ancien", "75", reader))
        for bad in (original, {**delegated, "properties": {
                **delegated["properties"], "chefLieu": "bad"}},
                {**delegated, "geometry": {"type": "Polygon", "coordinates": []}}):
            self.assertIsNone(verified_commune(
                "Village Ancien", "39", lambda _: response(),
                delegated_reader=lambda _: response(bad)))
        self.assertIsNone(verified_commune(
            "Village Ancien", None, lambda _: response(),
            delegated_reader=lambda _: response(delegated, delegated)))
        # An ambiguous or malformed exact ordinary result must not be
        # replaced by a delegated match.
        self.assertIsNone(verified_commune(
            "Village Ancien", None, lambda _: response(original, original),
            delegated_reader=lambda _: self.fail("unexpected fallback")))

    def test_historical_locality_uses_only_verified_current_commune_center(self):
        from official_historical_communes import COG_URL, HEADER
        import csv
        import io
        stream = io.StringIO()
        writer = csv.writer(stream)
        writer.writerow(HEADER)
        writer.writerow(["32", "2017-01-01", "COM", "39161", "0",
                         "VILLAGE ANCIEN", "Village Ancien", "Village Ancien",
                         "COM", "39162", "0", "COMMUNE NOUVELLE",
                         "Commune Nouvelle", "Commune Nouvelle"])
        history = stream.getvalue()
        calls = []
        def reader(url):
            calls.append(url)
            if url == search_url("Commune Nouvelle"):
                return response(feature("Commune Nouvelle", "39162", "39"))
            return response()
        result = verified_commune("Village Ancien", "39", reader,
                                  historical_reader=lambda: history)
        self.assertEqual(result["city"], "Village Ancien")
        self.assertEqual(result["geoCity"], "Commune Nouvelle")
        self.assertEqual(result["historicalInsee"], "39161")
        self.assertEqual(result["codeInsee"], "39162")
        self.assertEqual(result["historicalSource"], COG_URL)
        self.assertEqual(result["geoSource"], search_url("Commune Nouvelle"))
        self.assertEqual(len(calls), 3)
        self.assertIsNone(verified_commune(
            "Village Ancien", "39", lambda url: response(feature(
                "Commune Nouvelle", "39163", "39")) if url == search_url(
                    "Commune Nouvelle") else response(),
            historical_reader=lambda: history))
        self.assertIsNone(verified_commune(
            "Village Ancien", "39", lambda _: response(feature(
                "Village Ancien", "39161", "39", lon=float("nan"))),
            historical_reader=lambda: self.fail("Exact invalid match cannot fall back")))

    def test_transport_has_no_redirect_fallback_and_bounded_bytes(self):
        from unittest.mock import patch
        class Response:
            status = 302
            def getheader(self, key, default=""):
                return {"Content-Type": "application/geo+json",
                        "Content-Encoding": "identity"}.get(key, default)
            def read(self, maximum):
                return b"{}"
        class Connection:
            def __init__(self, *args, **kwargs):
                self.target = None
            def request(self, method, target, headers):
                self.target = target
                self.assert_local_request(method, target, headers)
            def assert_local_request(self, method, target, headers):
                if method != "GET" or not target.startswith("/communes?"):
                    raise AssertionError("Unpinned request")
            def getresponse(self):
                return Response()
            def close(self):
                return None
        with patch("official_admin_communes.DNSPinnedHTTPSConnection", Connection):
            with self.assertRaises(ValueError):
                fetch_admin_communes(search_url("Colonne"))


if __name__ == "__main__":
    unittest.main()
