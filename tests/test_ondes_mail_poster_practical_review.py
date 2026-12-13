"""Fixture-only practical comparison; no source values in public diagnostics."""
import copy
import unittest
from unittest.mock import patch

from scripts import ondes_mail_poster_practical_review as practical
from scripts import ondes_mail_festival_poster_confirmation as poster
from test_ondes_mail_festival_poster_confirmation import grid
from test_ondes_mail_festival_confirmation import mail,GO,CAT


class PosterPracticalReviewTests(unittest.TestCase):
    def setUp(self):
        self.catalogue=copy.deepcopy(CAT)
        self.entry=self.catalogue["festivals"][0]
        self.entry["price"]="22 € prévente / 25 € sur place ; moins de 12 ans gratuit"
        self.entry["notes"]="Ouverture à partir de 18h, Saint-Exemple (38160)."

    def preview(self,*lines,prefix=True):
        if prefix:
            lines=("22/05/2027","SAINT EXEMPLE (38160)",*lines)
        before=copy.deepcopy(self.catalogue)
        with patch.object(poster.documents,"isolated_text",return_value=grid(*lines)):
            r=poster.preview(mail(),GO,self.catalogue)
        self.assertEqual(self.catalogue,before)
        self.assertFalse(r["publicationAllowed"])
        self.assertEqual(r["productionWrites"],0)
        return r

    def test_real_catalogue_style_price_and_unavailable_references(self):
        r=self.preview("PAF 25€ PREV 22€","live 19H")
        a=r["practicalReview"]
        self.assertEqual(r["status"],"simulated",r)
        self.assertEqual(a["fields"],{"postalCode":"reference_unavailable",
                         "advance":"matching","onsite":"unread",
                         "admission":"reference_unavailable",
                         "live":"reference_unavailable","doors":"unread"})
        self.assertEqual((a["matchingCount"],a["unavailableCount"]),(1,3))
        self.assertFalse(a["notesInterpreted"])
        self.assertNotIn("38160",repr(a))
        self.assertNotIn("22",repr(a))

    def test_explicit_structured_fields_and_price_conflict(self):
        self.entry.update(postalCode="38160",liveTime="19:00",doorsTime="18h")
        a=self.preview("PREV 22€ SUR PLACE 25€","live 19H","Ouverture 18h")
        self.assertEqual(a["practicalReview"]["matchingCount"],5)
        for lines in (("PREV 23€",),("live 20H",),("Ouverture 17h",)):
            r=self.preview(*lines)
            self.assertEqual((r["status"],r["reason"]),("held","poster_conflict"),r)
            self.assertEqual(r["practicalReview"]["conflictCount"],1)
        self.entry["postalCode"]="38161"
        r=self.preview("PREV 22€")
        self.assertEqual(r["status"],"held")
        self.assertEqual(r["practicalReview"]["fields"]["postalCode"],"conflict")

    def test_complex_price_is_never_reduced_to_a_single_tariff(self):
        for price in ("22 € prévente / 25 € sur place (2026)",
                      "Prévente : ven. 23 € / sam. 35 € / pass 2 jours 48 €",
                      "24 € prévente (+ frais) ; 29 € sur place",
                      "22 € prévente / 23 € prévente",
                      "18–22 € jour / 35 € pass","22 € prévente / gratuit enfant",
                      "22 € prévente / 25 € sur place ; tarifs étudiants disponibles"):
            with self.subTest(price=price):
                self.entry["price"]=price
                self.assertEqual(practical.price_reference(self.entry),{})
                a=self.preview("PREV 22€")["practicalReview"]
                self.assertEqual(a["fields"]["advance"],"reference_unavailable")
        self.entry["price"]="22 € prévente"
        self.entry["endDate"]="2027-05-23"
        self.assertEqual(practical.price_reference(self.entry),{})

    def test_no_practical_comparison_without_date_city_and_unique_edition(self):
        self.assertIsNone(self.preview("PREV 22€",prefix=False)["practicalReview"])
        self.assertIsNone(self.preview("23/05/2027","PREV 22€")["practicalReview"])
        self.catalogue["festivals"].append(copy.deepcopy(self.entry))
        self.assertIsNone(self.preview("PREV 22€")["practicalReview"])

    def test_exact_amount_and_label_are_preserved(self):
        self.entry["price"]="Prévente : 22,50 € ; PAF 25 €"
        self.assertEqual(practical.price_reference(self.entry),{"advance":2250,"admission":2500})
        r=self.preview("PAF 25€ PREV 22€")
        self.assertEqual(r["practicalReview"]["fields"]["admission"],"matching")
        self.assertEqual(r["practicalReview"]["fields"]["advance"],"conflict")
        self.assertEqual(r["practicalReview"]["fields"]["onsite"],"unread")
