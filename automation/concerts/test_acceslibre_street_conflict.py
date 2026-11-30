"""Synthetic tests: matching establishments are research, never street aliases."""
import copy
import unittest

import acceslibre_street_conflict as conflict

SITE = {"name": "Salle Exemple", "city": "Ville Exemple",
        "address": "120 boulevard des Artistes", "postalCode": "75018"}
TAGS = {"name": "Salle Exemple", "addr:city": "Ville Exemple",
        "addr:street": "boulevard Ancien", "addr:postcode": "75018",
        "addr:housenumber": "120", "website": "https://salle.example.org/"}
ROW = {"id": "test-erp", "name": "Salle Exemple", "commune": "Ville Exemple",
       "postal_code": "75018", "numero": "120", "voie": "boulevard des Artistes",
       "site_internet": "https://www.salle.example.org/accueil",
       "latitude": "48.88201", "longitude": "2.34101"}
CENTER = (48.882, 2.341)
OSM = (48.88203, 2.34103)
URL = "https://salle.example.org/"


class AcceslibreStreetConflictTests(unittest.TestCase):
    def check(self, site=SITE, tags=TAGS, osm=OSM, center=CENTER,
              url=URL, rows=None):
        return conflict.corroborate(site, tags, osm, center, url,
                                    [ROW] if rows is None else rows)

    def test_exact_concordance_is_research_only_and_inputs_unchanged(self):
        before = copy.deepcopy((SITE, TAGS, ROW))
        result = self.check()
        self.assertTrue(result["namedVenueAndAddressCorroborated"])
        self.assertFalse(result["streetRenameProved"])
        self.assertFalse(result["publicationAllowed"])
        self.assertEqual(result["approvalsProposed"], 0)
        self.assertEqual(result["osmStreet"], "boulevard Ancien")
        self.assertEqual((SITE, TAGS, ROW), before)

    def test_rejects_nearby_different_room_or_address(self):
        for changes in ({"numero": "122"}, {"voie": "boulevard Autre"},
                        {"site_internet": "https://autre.example.org/"},
                        {"latitude": "48.884"}, {"latitude": "nan"},
                        {"longitude": None}):
            with self.subTest(changes=changes):
                self.assertIsNone(self.check(rows=[dict(ROW, **changes)]))
        for changes in ({"name": "Autre salle"}, {"addr:city": "Autre"},
                        {"addr:postcode": "75019"}, {"addr:housenumber": "122"},
                        {"addr:street": "boulevard des Artistes"},
                        {"website": "http://salle.example.org/"},
                        {"contact:website": "https://autre.example.org/"}):
            with self.subTest(changes=changes):
                self.assertIsNone(self.check(tags=dict(TAGS, **changes)))
        self.assertIsNone(self.check(osm=(48.884, 2.341)))
        self.assertIsNone(self.check(site=dict(SITE, address="boulevard des Artistes")))

    def test_ambiguity_fails_closed_even_if_other_row_incomplete(self):
        for competitor in (dict(ROW, id="other"), dict(ROW, id="other", latitude=None),
                           dict(ROW, numero="122"), dict(ROW, id="")):
            with self.subTest(competitor=competitor):
                self.assertIsNone(self.check(rows=[ROW, competitor]))
        self.assertIsNotNone(self.check(rows=[ROW, dict(ROW)]))
        self.assertIsNotNone(self.check(rows=[dict(ROW, commune="Autre"), ROW]))

    def test_legacy_http_directory_url_is_passive_only(self):
        for url in ("http://salle.example.org", "http://www.salle.example.org/"):
            with self.subTest(url=url):
                result = self.check(rows=[dict(ROW, site_internet=url)])
                self.assertIsNotNone(result)
                self.assertFalse(result["publicationAllowed"])
        for url in ("http://clone.example.org", "http://salle.example.org:8080",
                    "http://user@salle.example.org", "http://salle.example.org/?x=1",
                    "http://salle.example.org/#x",
                    "http://salle.example.org.evil.example.org",
                    "http://salle.example.org/\\evil", "http://salle.example.org/\t"):
            with self.subTest(url=url):
                self.assertIsNone(self.check(rows=[dict(ROW, site_internet=url)]))
        self.assertIsNone(self.check(url="http://salle.example.org/"))
        self.assertIsNone(self.check(tags=dict(TAGS, website="http://salle.example.org/")))

    def test_no_result_without_same_host_number_and_all_coordinates(self):
        self.assertIsNone(self.check(rows=[]))
        self.assertIsNone(self.check(url="https://clone.example.org/"))
        self.assertIsNone(self.check(center=(0, 0)))
        self.assertIsNone(self.check(osm=None))


if __name__ == "__main__":
    unittest.main()
