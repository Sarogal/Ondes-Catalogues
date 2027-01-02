"""Offline-only checks for the private farm proof gate."""
import copy
from datetime import date
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from ptitesondes_private_teaching_farm_evidence import qualify_private_teaching_farm
from ptitesondes_open_world_permanent_place_evidence import (
    corroborate_place, mapped_place_kind, private_teaching_farm_location,
)
from ptitesondes_datatourisme_family_place_discovery import FLAGS


class PrivateFarmEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.city, self.venue, self.zip = "Ville", "Ferme des chèvres", "12345"
        self.url = "https://ferme.example/lieu"
        self.vocation = "Notre ferme pédagogique accueille les familles toute l’année."
        self.activity = "Découverte des animaux et visite de la ferme."
        self.osm = {"elements": [{"type": "node", "id": 123, "lat": 45.1, "lon": 3.1,
                    "tags": {"name": self.venue, "tourism": "attraction",
                             "addr:city": self.city, "addr:postcode": self.zip,
                             "addr:street": "Rue des Prés", "website": self.url}}]}
        self.admin = [{"nom": self.city, "code": self.zip, "codesPostaux": [self.zip],
                       "departement": {"nom": "Département", "code": "12"},
                       "region": {"nom": "Région", "code": "76"},
                       "codeDepartement": "12", "codeRegion": "76"}]

    def page(self, vocation=None, activity=None, address="Rue des Prés, 12345 Ville", extra=""):
        return (f"<main><h1>{self.venue}</h1><p>{address}</p>"
                f"<p>{self.vocation if vocation is None else vocation}</p>"
                f"<p>{self.activity if activity is None else activity}</p>{extra}</main>")

    def proof(self, html=None, osm=None, admin=None, insee=None):
        return qualify_private_teaching_farm(
            self.city, self.venue, self.zip, self.zip if insee is None else insee,
            self.url, self.page() if html is None else html,
            self.osm if osm is None else osm, self.admin if admin is None else admin,
            date(2027, 1, 2))

    def test_positive_private_only(self):
        result = self.proof()
        self.assertIsNotNone(result)
        self.assertEqual(result["status"], "private_teaching_farm_evidence_found")
        self.assertEqual(result["category_hint_only"], "ferme-pedagogique")
        self.assertEqual(result["insee"], "12345")
        self.assertEqual(result["address_claim"], "Rue des Prés, 12345 Ville")
        self.assertTrue(result["recurring_visit_claim_confirmed"])
        for flag, value in FLAGS.items():
            self.assertEqual(result[flag], value)
        for key in ("age", "price", "opening_hours", "sessions"):
            self.assertNotIn(key, result)

    def test_no_public_scope_expansion(self):
        self.assertIsNone(mapped_place_kind(self.osm["elements"][0]["tags"]))
        self.assertIsNone(corroborate_place(self.city, self.venue, self.zip,
                                           self.url, self.page(), self.osm))
        hint = private_teaching_farm_location(self.city, self.venue, self.zip,
                                                self.url, self.page(), self.osm)
        self.assertEqual(hint["status"], "private_farm_location_only")
        self.assertFalse(hint["public_eligible"])

    def test_reservation_and_numberless_address(self):
        html = self.page(vocation="Notre ferme pédagogique propose des visites en famille sur réservation chaque samedi.")
        self.assertIsNotNone(self.proof(html))

    def test_petting_zoo_is_only_location_hint(self):
        tags = self.osm["elements"][0]["tags"]
        tags.update(tourism="zoo", zoo="petting_zoo")
        self.assertIsNotNone(self.proof())
        self.assertIsNone(self.proof(self.page(vocation="Ouverte aux familles toute l’année.")))

    def test_refuse_nonqualifying_claims(self):
        for phrase in (
            "Notre exploitation agricole accueille les familles toute l’année.",
            "Notre ferme pédagogique accueille les familles.",
            "Notre ferme pédagogique accueille les familles. ",
            "Notre ferme pédagogique accueille les groupes scolaires toute l’année.",
            "Notre ferme pédagogique accueille les familles toute l’année uniquement lors de la journée portes ouvertes.",
            "Notre ferme pédagogique accueille les familles toute l’année. Réservée uniquement aux groupes.",
            "Notre ferme pédagogique accueille les familles toute l’année. Pas de visite en famille.",
            "Notre ferme pédagogique n’accueille pas les familles toute l’année.",
        ):
            with self.subTest(phrase=phrase):
                self.assertIsNone(self.proof(self.page(vocation=phrase,
                    extra="<p>Horaires d’ouverture de la boutique.</p>")))

    def test_missing_activity_or_main_proof(self):
        self.assertIsNone(self.proof(self.page(activity="Vente de produits locaux.")))
        html = self.page().replace("<main>", "<footer>").replace("</main>", "</footer>")
        self.assertIsNone(self.proof(html))
        self.assertIsNone(self.proof(self.page(address="Rue des Prés, 54321 Ville")))

    def test_independent_location_failures(self):
        for key, value in (("website", "https://other.example"), ("addr:city", "Autre"),
                           ("addr:postcode", "54321"), ("access", "private"),
                           ("tourism", "hotel")):
            osm = copy.deepcopy(self.osm)
            osm["elements"][0]["tags"][key] = value
            with self.subTest(key=key):
                self.assertIsNone(self.proof(osm=osm))
        osm = copy.deepcopy(self.osm)
        osm["elements"][0]["type"] = "way"
        self.assertIsNone(self.proof(osm=osm))
        osm = copy.deepcopy(self.osm)
        osm["elements"].append(dict(osm["elements"][0], id=124))
        self.assertIsNone(self.proof(osm=osm))

    def test_administration_failures(self):
        self.assertIsNone(self.proof(insee="54321"))
        self.assertIsNone(self.proof(admin=[]))
        admin = copy.deepcopy(self.admin)
        admin[0]["codeRegion"] = "17"
        self.assertIsNone(self.proof(admin=admin))


if __name__ == "__main__":
    unittest.main()
