"""Offline shared Concerts venue point contract and actual registry witness."""
import sys
from pathlib import Path
import unittest
from copy import deepcopy

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"festival-automation"))

from grossesondes_shared_concert_venue_geo import load_venues, resolve_venue, shared_venue_fields
from grossesondes_existing_official_updates import apply_independently_verified_updates
from grossesondes_cloud_sync import _verified_official_update_delta
from grossesondes_reviewed_venue_city import reviewed_current_city
from official_admin_communes import search_url
from test_grosses_existing_official_updates import ReviewedVenueCommuneTests, doc, DAY


class SharedVenueGeoTests(unittest.TestCase):
    def fixture(self):
        f = ReviewedVenueCommuneTests()
        old = f.superbowl_row()
        old.update(city="Rennes", geoCity="Rennes", geoInsee="35238",
                   lat=48.1, lon=-1.67, showOnMap=True, geoPrecision="commune",
                   geoSource=search_url("Rennes"), geoVerification={
                       "proofMode":"current-edition-commune-direct-official.v1",
                       "officialSite":f.OTHER, "markerMeaning":"centre_indicatif_de_commune",
                       "firstObserved":DAY, "verifiedAt":DAY})
        return f,old

    def test_exact_address_and_no_duplicate(self):
        rows = load_venues()
        v = resolve_venue("Le Jardin Moderne","Rennes","11 rue du Manoir de Servigné","35000",rows)
        self.assertIsNotNone(v)
        self.assertEqual(v["markerMeaning"],"centre_indicatif_du_batiment")
        for street,postal in (("12 rue du Manoir de Servigné","35000"),
                              ("11 rue du Manoir de Servigné","35200")):
            self.assertIsNone(resolve_venue("Le Jardin Moderne","Rennes",street,postal,rows))
        match = next(r for r in rows if r["id"]==v["venueId"])
        self.assertIsNone(resolve_venue("Le Jardin Moderne","Rennes",
                          "11 rue du Manoir de Servigné","35000",rows+[match]))

    def test_current_address_and_publisher_guard(self):
        f,old = self.fixture()
        before = doc(old)
        out,report = apply_independently_verified_updates(
            before,before,DAY,fetch={f.OTHER:f.ANNOUNCEMENT,f.TOURISM:f.ADDRESS}.__getitem__,
            limit=1,tick=0,commune_resolver=lambda *_:None)
        new = out["festivals"][0]
        self.assertEqual(new["venue"],"Le Jardin Moderne")
        self.assertEqual(new["geoPrecision"],"lieu")
        self.assertEqual(new["geoVerification"]["markerMeaning"],"centre_indicatif_du_batiment")
        self.assertTrue(new["futureVenueConfirmed"])
        self.assertTrue(_verified_official_update_delta(old,new))
        self.assertFalse(_verified_official_update_delta(old,dict(new,lat=49.0)))
        self.assertFalse(_verified_official_update_delta(old,dict(new,auditSources=[f.OTHER])))
        self.assertFalse(_verified_official_update_delta(old,dict(new,geoCity="Paris")))
        self.assertEqual(report["accepted"],[old["slug"]])

    def test_wrong_address_keeps_commune(self):
        f,old = self.fixture()
        for bad in (f.ADDRESS.replace("11 rue","12 rue"),
                    f.ADDRESS.replace("26 juin 2027","27 juin 2027"),
                    f.ADDRESS.replace("Le Jardin Moderne","Autre salle")):
            claim = reviewed_current_city(old,f.ANNOUNCEMENT,lambda _:bad)
            self.assertIsNone(shared_venue_fields(old,claim,DAY))
        self.assertIsNone(shared_venue_fields(old,None,DAY))
