"""An advisory corroboration must not change the normal geographic refusal."""
import datetime as dt
import unittest
from unittest.mock import patch
from xml.sax.saxutils import quoteattr

import acceslibre_held_street_replay as replay
import existing_venue_geo_evidence as evidence
import independent_named_site_geo as geo

DAY = dt.date(2026, 11, 30)
SITE = {"id": "test", "name": "Salle Exemple", "city": "Nantes",
        "address": "120 boulevard des Artistes", "postalCode": "44000",
        "region": "Pays de la Loire", "geoPrecision": "salle (à recontrôler)"}
URL = "https://salle.example.org/"
CENTER = (47.2, -1.5)
TAGS = {"name": SITE["name"], "addr:city": SITE["city"],
        "addr:postcode": SITE["postalCode"], "addr:housenumber": "120",
        "addr:street": "boulevard Ancien", "website": URL}
ROW = {"id": "erp-1", "name": SITE["name"], "commune": SITE["city"],
       "postal_code": SITE["postalCode"], "numero": "120",
       "voie": "boulevard des Artistes", "site_internet": URL,
       "latitude": "47.2", "longitude": "-1.5"}


def xml_node(identifier, tags):
    data = "".join("<tag k=" + quoteattr(k) + " v=" + quoteattr(v) + "/>"
                   for k, v in tags.items())
    return f'<node id="{identifier}" lat="47.2" lon="-1.5">{data}</node>'


def fetcher(*nodes):
    return lambda url, limit: ('<osm version="0.6">' + "".join(nodes) + "</osm>", url)


class HeldStreetReplayTests(unittest.TestCase):
    def test_observer_cannot_convert_a_refusal_into_success(self):
        seen = []
        with patch.object(geo, "_registered_address", return_value=False):
            def observer(site, tags, position, center, url, match):
                seen.append((site, tags))
                tags["addr:street"] = "boulevard des Artistes"
                site["address"] = "changed"
                return True
            with self.assertRaises(geo.NamedFeatureHeld) as held:
                geo._osm_map(SITE, CENTER, fetcher(xml_node(1, TAGS)),
                             official_website=URL, street_conflict_observer=observer)
            self.assertEqual(held.exception.code, "osm_street_conflict")
            self.assertEqual(len(seen), 1)
            self.assertEqual(SITE["address"], "120 boulevard des Artistes")

    def test_no_observation_for_ambiguous_feature_or_normal_success(self):
        def observer(*args):
            self.fail("unexpected observation")
        with patch.object(geo, "_registered_address", return_value=False):
            with self.assertRaises(geo.NamedFeatureHeld) as held:
                geo._osm_map(SITE, CENTER, fetcher(xml_node(1, TAGS), xml_node(2, TAGS)),
                             official_website=URL, street_conflict_observer=observer)
            self.assertEqual(held.exception.code, "osm_multiple_named_features")
            result = geo._osm_map(SITE, CENTER,
                fetcher(xml_node(1, dict(TAGS, **{"addr:street": "boulevard des Artistes"}))),
                official_website=URL, street_conflict_observer=observer)
            self.assertTrue(result[0].endswith("/1"))

    def test_replay_keeps_corroboration_private_and_still_held(self):
        def verify(source, venue, *, street_conflict_observer):
            street_conflict_observer(SITE, TAGS, CENTER, CENTER, URL,
                                     ("https://www.openstreetmap.org/node/1", *CENTER, "named-site-point"))
            raise evidence.StandaloneGeoHeld("registered_geo",
                    geo.NamedFeatureHeld("osm_street_conflict"))
        result = replay.replay({"venues": [SITE]}, DAY, lambda *args: ROW,
                               source_for=lambda v: URL, verify=verify)
        self.assertEqual(result["counts"], {"corroborated_street_conflict": 1})
        self.assertEqual(result["dossiers"][0]["venueId"], "test")
        self.assertFalse(result["dossiers"][0]["publicationAllowed"])
        self.assertFalse(result["publicationAllowed"])
        self.assertEqual(result["approvalsProposed"], 0)

    def test_no_replay_without_cache_registered_source_or_eligible_pin(self):
        def never(*args, **kwargs):
            self.fail("unexpected network")
        for venue, hint, source in ((SITE, None, URL), (SITE, ROW, None),
                (dict(SITE, geoPrecision="named-site-point"), ROW, URL)):
            result = replay.replay({"venues": [venue]}, DAY, lambda *a: hint,
                                   source_for=lambda v: source, verify=never)
            self.assertEqual(result["examined"], 0)


if __name__ == "__main__":
    unittest.main()
