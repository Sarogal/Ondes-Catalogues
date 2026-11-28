import unittest
from radio_production_provenance import classify


class ProductionProvenanceTests(unittest.TestCase):
    def test_old_mirror_never_official(self):
        self.assertEqual(classify("https://raw.githubusercontent.com/Sarogal/Ondes-Catalogues/feature/test/logo.png"), "historical_mirror_rediscover")

    def test_external_url_is_only_recheck(self):
        self.assertEqual(classify("https://radio.example.org/logo.png"), "legacy_external_recheck")

    def test_query_held(self):
        self.assertEqual(classify("https://radio.example.org/logo.png?size=200"), "legacy_query_held")

    def test_social_held(self):
        self.assertEqual(classify("https://www.instagram.com/radio/"), "social_source_held")

    def test_missing(self):
        self.assertEqual(classify(None), "rediscover_station_artwork")

    def test_unsafe(self):
        self.assertEqual(classify("http://radio.example.org/logo.png"), "unsafe_source_held")
