"""Synthetic tours: explicit shared billing, no guest or date inheritance."""
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts import ondes_mail_tour_tables as tours
from scripts import ondes_mail_mime_pipeline as pipeline
from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as org
from scripts import ondes_mail_fixture_cycle as cycle
from test_ondes_mail_go_bridge import raw_mail
from test_ondes_mail_organizers import GO, PO, KEY, ORG, entry, evidence
from test_ondes_mail_provenance import NOW
from test_ondes_mail_fixture_cycle import attest

HEADER="Tournée — Artistes communs à toutes les dates : « Fixture Alpha ; Fixture Beta »"
COLUMNS="Date | Salle | Ville | Heure | Invités | Tarif"
FIRST="1er mai 2027 | Salle fictive A | Ville fictive A | 20h | Fixture Gamma | 15 €"
SECOND="2027-05-03 | Salle fictive B | Ville fictive B | | | Gratuit"
THIRD="05/05/2027 | Salle fictive C | Ville fictive C | 19h30 | Fixture Delta |"


def table(*rows,header=HEADER,columns=COLUMNS):
    return "\n".join((header,columns,*rows))


class TourTests(unittest.TestCase):
    def parse(self,text,app=GO):
        result=tours.analyze(text,app)
        for flag in ("publicationAllowed","senderAuthenticated","publicUseVerified","eventIdentityVerified"):
            self.assertFalse(result[flag])
        return result

    def test_explicit_shared_bill_and_local_guests(self):
        result=self.parse(table(FIRST,SECOND,THIRD))
        self.assertEqual(result["classification"],"structured_research")
        a,b,c=result["events"]
        self.assertEqual(a["artists"],["Fixture Alpha","Fixture Beta","Fixture Gamma"])
        self.assertEqual(b["artists"],["Fixture Alpha","Fixture Beta"])
        self.assertEqual(c["artists"],["Fixture Alpha","Fixture Beta","Fixture Delta"])
        self.assertEqual(a["time"],"20:00")
        self.assertEqual(a["priceCents"],1500)
        self.assertEqual(b["priceCents"],0)
        self.assertNotIn("time",b)
        self.assertNotIn("priceCents",c)
        self.assertEqual(c["date"],"2027-05-05")
        self.assertNotIn("address",c)

    def test_optional_columns_absent(self):
        result=self.parse(table("2027-05-01 | Salle A | Commune A",
                                "2027-05-02 | Salle B | Commune B",
                                columns="Date | Salle | Ville"))
        self.assertEqual(len(result["events"]),2)
        self.assertNotIn("time",result["events"][0])

    def test_explicit_common_scope_required(self):
        for header in ("Tournée de Fixture Alpha", "Artistes : Fixture Alpha",
                       "Tournée — Artistes : « Fixture Alpha »"):
            self.assertEqual(self.parse(table(FIRST,SECOND,header=header))["events"],[])
        self.assertEqual(self.parse(table(FIRST,SECOND),PO)["events"],[])

    def test_invalid_or_incomplete_date_holds_all(self):
        for row in (SECOND.replace("2027-05-03","3 mai"),
                    SECOND.replace("2027-05-03","2027-02-30"),
                    SECOND.replace("Salle fictive B",""),
                    SECOND.replace("Ville fictive B",""),
                    SECOND.replace("2027-05-03","2027-05-03 au 2027-05-04"),
                    "Autre date à confirmer"):
            with self.subTest(row=row):
                result=self.parse(table(FIRST,row))
                self.assertEqual(result["classification"],"quarantined")
                self.assertEqual(result["events"],[])

    def test_exact_duplicates_and_same_slot_conflicts(self):
        result=self.parse(table(FIRST,SECOND,FIRST))
        self.assertEqual(result["duplicateBlocks"],1)
        self.assertEqual(len(result["events"]),2)
        for changed in (FIRST.replace("20h","21h"),
                        FIRST.replace("15 €","16 €"),
                        FIRST.replace("Fixture Gamma","Fixture Delta")):
            result=self.parse(table(FIRST,changed))
            self.assertEqual(result["quarantineReason"],"tour_slot_conflict")
            self.assertEqual(result["events"],[])

    def test_restrictions_and_invisible_fields_hold(self):
        for text in (table(FIRST,SECOND)+"\nSous embargo",
                     table(FIRST,SECOND.replace("Salle fictive B","Salle annulée")),
                     table(FIRST,SECOND.replace("Salle fictive B","press@example.invalid")),
                     table(FIRST,SECOND.replace("Salle fictive B","Salle\u202eB")),
                     table(FIRST,SECOND.replace("Salle fictive B","https://example.invalid/x"))):
            result=self.parse(text)
            self.assertEqual(result["classification"],"quarantined")
            self.assertEqual(result["events"],[])

    def test_limits_and_column_binding(self):
        with patch.object(tours,"MAX_ROWS",2):
            self.assertEqual(self.parse(table(FIRST,SECOND,THIRD))["quarantineReason"],"tour_limit")
        for cols in ("Date | Salle | Ville | Ville | Invités | Tarif",
                     "Date | Ville | Salle | Heure | Invités | Tarif",
                     "Date | Salle | Ville | Heure | Unknown | Tarif"):
            self.assertEqual(self.parse(table(FIRST,SECOND,columns=cols))["classification"],"quarantined")

    def test_mime_single_body_only_no_names_in_report(self):
        raw=raw_mail(table(FIRST,SECOND,THIRD))
        result=pipeline.analyze(raw,GO,KEY)
        self.assertEqual(result["structuredCandidates"],3)
        self.assertNotIn("Fixture Alpha",repr(result))
        result=pipeline.analyze(raw_mail(table(FIRST,SECOND),attachment=True),GO,KEY,
                                document_reader=lambda *_:"Concert metal 2027-05-01")
        self.assertEqual(result["structuredCandidates"],0)

    def test_fixture_cycle_three_separate_concert_references_and_replay(self):
        raw=raw_mail(table(FIRST,SECOND,THIRD))
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"go.sqlite"
            db=collector.open_state(path,GO,KEY)
            try:
                org.initialize(db,GO,KEY)
                org.record(db,GO,KEY,entry("register",app=GO,organization=ORG))
                org.record(db,GO,KEY,entry("verify_identity",app=GO,evidence=evidence()))
                cycle.initialize(db,GO,KEY)
            finally:
                db.close()
            with patch("socket.create_connection",side_effect=AssertionError):
                first=cycle.run(path,GO,KEY,epoch=8,messages={1:raw},now=NOW,
                                bootstrap="history",attest_fixture=attest)
                second=cycle.run(path,GO,KEY,epoch=8,messages={1:raw},now=NOW,
                                 bootstrap="history",attest_fixture=attest)
            self.assertEqual(first["status"],"simulated")
            self.assertEqual(first["report"]["referrals"]["pendingByMotor"],{"concerts":3,"festivals":0})
            self.assertEqual(second["report"]["referrals"]["pending"],3)
