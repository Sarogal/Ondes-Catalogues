"""Synthetic event block fixtures; no IMAP, storage, network or Publisher."""
import unittest
from unittest.mock import patch
from scripts import ondes_mail_event_blocks as blocks

GO="grossesondes"
PO="ptitesondes"
CONCERT="""Type : Concert
Artistes : Fixture Alpha ; Fixture Beta
Date : 1er mai 2027
Horaire : 20h30
Salle : Salle fictive A
Commune : Ville fictive A
Adresse : 12 rue fictive
Code postal : 34000
Tarif : 15,50 €
Organisateur : Association fictive
Billetterie : https://billetterie.example.invalid/concert
Site officiel : https://scene.example.invalid/annonce"""
SECOND="""Type : Concert
Artistes : Fixture Alpha
Date : 2027-05-03
Horaire : 21h
Salle : Salle fictive B
Commune : Ville fictive B"""
FESTIVAL="""Type : Festival
Nom du festival : Festival fictif
Édition : 5
Date de début : 2027-06-01
Date de fin : 2027-06-03
Lieu : Site fictif
Ville : Commune fictive
Programmation : Fixture Alpha + Fixture Beta
Tarif : 30 €"""
OUTING="""Type : Sortie jeunesse
Titre : Conte fictif
Date : 2027-04-04
Heure : 10h
Lieu : Médiathèque fictive
Commune : Ville fictive
Tranche d'âge : 3 à 8 ans
Tarif : Gratuit
Réservation : obligatoire"""
PLACE="""Type : Lieu permanent
Nom : Médiathèque fictive
Lieu : Espace jeunesse fictif
Commune : Ville fictive
Âge : À partir de 3 ans"""


class EventBlocksTests(unittest.TestCase):
    def inspect(self,text,app=GO):
        result=blocks.analyze(text,app)
        self.assertTrue(result["privateTransientOnly"])
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["publicUseVerified"])
        self.assertFalse(result["senderAuthenticated"])
        self.assertFalse(result["eventIdentityVerified"])
        return result

    def test_explicit_concert_fields_and_no_network(self):
        with patch("socket.create_connection",side_effect=AssertionError):
            result=self.inspect(CONCERT)
        self.assertEqual(result["classification"],"structured_research")
        row=result["events"][0]
        self.assertEqual(row["artists"],["Fixture Alpha","Fixture Beta"])
        self.assertEqual(row["date"],"2027-05-01")
        self.assertEqual(row["time"],"20:30")
        self.assertEqual(row["priceCents"],1550)
        self.assertEqual(row["address"],"12 rue fictive")
        self.assertEqual(row["postalCode"],"34000")
        self.assertTrue(row["ticketUrlPresent"])
        self.assertTrue(row["officialUrlPresent"])
        self.assertNotIn("example.invalid",repr(result))

    def test_multi_date_programming_no_cross_association(self):
        result=self.inspect(CONCERT+"\n\n"+SECOND)
        a,b=result["events"]
        self.assertEqual((a["date"],a["venue"],a["time"]),("2027-05-01","Salle fictive A","20:30"))
        self.assertEqual((b["date"],b["venue"],b["time"]),("2027-05-03","Salle fictive B","21:00"))
        self.assertNotIn("address",b)
        self.assertNotIn("priceCents",b)

    def test_festival_edition_range_and_lineup(self):
        row=self.inspect(FESTIVAL)["events"][0]
        self.assertEqual(row["kind"],"festival")
        self.assertEqual(row["edition"],5)
        self.assertEqual(row["endDate"],"2027-06-03")
        self.assertEqual(row["artists"],["Fixture Alpha","Fixture Beta"])
        self.assertEqual(row["priceCents"],3000)

    def test_outing_and_place_are_separate_and_no_invented_dates(self):
        a,b=self.inspect(OUTING+"\n\n"+PLACE,PO)["events"]
        self.assertEqual(a["kind"],"outing")
        self.assertEqual(a["ageYears"],{"minimumYears":3,"maximumYears":8})
        self.assertEqual(a["priceCents"],0)
        self.assertEqual(a["reservationMode"],"required")
        self.assertEqual(b["kind"],"permanent_place")
        self.assertEqual(b["ageYears"],{"minimumYears":3,"maximumYears":None})
        self.assertNotIn("date",b)
        self.assertNotIn("time",b)
        self.assertEqual(self.inspect(OUTING)["quarantineReason"],"kind_outside_scope")
        self.assertEqual(self.inspect(CONCERT,PO)["quarantineReason"],"kind_outside_scope")

    def test_duplicate_blocks_and_conflicting_labels(self):
        result=self.inspect(CONCERT+"\n\n"+CONCERT)
        self.assertEqual(len(result["events"]),1)
        self.assertEqual(result["duplicateBlocks"],1)
        for text in (CONCERT+"\nDate : 2027-05-02",
                     CONCERT+"\nVille : autre ville",
                     CONCERT+"\n\n"+SECOND.replace("Salle : Salle fictive B\n",""),
                     CONCERT.replace("Artistes : Fixture Alpha ; Fixture Beta","Artistes : Fixture Alpha ; Fixture Alpha")):
            result=self.inspect(text)
            self.assertEqual(result["classification"],"quarantined")
            self.assertEqual(result["events"],[])

    def test_restricted_child_contact_and_false_change_hold_entire_input(self):
        for suffix,reason in (
            ("\nDescription : Sous embargo","restricted_notice"),
            ("\nDescription : Date de naissance","child_privacy_risk"),
            ("\nDescription : Concert annulé","event_change_unverified"),
            ("\nContact : personnel@example.invalid","personal_contact_risk"),
            ("\nContact : 06 00 00 00 00","personal_contact_risk"),
        ):
            result=self.inspect(CONCERT+"\n\n"+SECOND+suffix)
            self.assertEqual(result["quarantineReason"],reason)
            self.assertEqual(result["events"],[])

    def test_ambiguous_dates_age_prices_and_links_refused(self):
        for raw,app,reason in (
            (CONCERT.replace("1er mai 2027","1er mai"),GO,"date_not_explicit"),
            (CONCERT.replace("20h30","soir"),GO,"time_not_explicit"),
            (CONCERT.replace("15,50 €","15 à 30 €"),GO,"price_ambiguous"),
            (OUTING.replace("3 à 8 ans","Tout public"),PO,"age_ambiguous"),
            (FESTIVAL.replace("2027-06-03","2027-05-30"),GO,"date_order"),
            (CONCERT.replace("/concert","/concert?token=secret"),GO,"link_held"),
            (CONCERT.replace("https://scene.example.invalid/annonce","https://127.0.0.1/annonce"),GO,"link_held"),
        ):
            result=self.inspect(raw,app)
            self.assertEqual(result["quarantineReason"],reason)
            self.assertEqual(result["events"],[])

    def test_natural_language_not_silently_converted_and_no_inherited_fields(self):
        for text in ("Concert le 1er mai 2027 à Ville fictive",
                     CONCERT+"\n\nDate : 2027-05-03\nSalle : Salle B\nCommune : Ville B",
                     "\n\n".join([CONCERT]*(blocks.MAX_BLOCKS+1))):
            self.assertEqual(self.inspect(text)["events"],[])
