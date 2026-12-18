import unittest

from scripts import ondes_mail_spreadsheet_changes as changes
from scripts import ondes_mail_csv_research as normal

GO="grossesondes"
PO="ptitesondes"
H="Type;Statut;Date initiale;Groupe;Salle;Ville;Nouvelle date"
C="Concert;Annulé;2027-05-01;Fixture Alpha;Salle A;Ville A;"
R="Concert;Reporté;2027-05-01;Fixture Alpha;Salle A;Ville A;2027-06-01"


def body(*rows):
    return "\n".join(rows).encode("utf-8")


class ChangeTests(unittest.TestCase):
    def get(self,*rows,app=GO):
        r=changes.analyze_csv(body(*rows),app)
        self.assertEqual(r["classification"],"private_change_research",r["quarantineReason"])
        self.assertFalse(r["mutationAllowed"])
        self.assertFalse(r["publicationAllowed"])
        return r

    def held(self,*rows,app=GO):
        r=changes.analyze_csv(body(*rows),app)
        self.assertEqual(r["classification"],"quarantined")
        self.assertEqual(r["changes"],[])
        self.assertEqual(r["fieldProvenance"],[])
        return r

    def test_cancel_explicit_identity(self):
        r=self.get(H,C)
        item=r["changes"][0]
        self.assertEqual(item["change"],"cancel")
        self.assertEqual(item["oldEvent"]["date"],"2027-05-01")
        self.assertIsNone(item["newDate"])
        self.assertTrue(item["requiresIndependentVerification"])
        self.assertFalse(item["oldEvent"]["eventIdentityVerified"])

    def test_reschedule_old_new_provenance(self):
        r=self.get(H,R)
        self.assertEqual(r["changes"][0]["newDate"],"2027-06-01")
        p=r["fieldProvenance"][0][0]
        self.assertEqual(p["date"],{"sheetIndex":1,"row":2,"column":3})
        self.assertEqual(p["newDate"]["column"],7)

    def test_missing_old_date_or_identity(self):
        self.held(H,R.replace("2027-05-01",""))
        self.held(H,C.replace("Fixture Alpha",""))
        self.held(H,C.replace("Salle A",""))

    def test_new_date_required_distinct_valid(self):
        for v in ("","2027-05-01","2027-02-30","01/06"):
            self.held(H,R.replace("2027-06-01",v))
        self.held(H,C+"2027-06-01")

    def test_status_exact_no_inference(self):
        for v in ("À confirmer","Confirmé","Non annulé","Annulé ou reporté"):
            self.held(H,C.replace("Annulé",v))

    def test_privacy_and_change_words_outside_status(self):
        for v in ("embargo","usage interne","fixture@example.org","concert annulé","reporté"):
            self.held(H,C.replace("Fixture Alpha",v))

    def test_duplicates_keep_origins(self):
        r=self.get(H,C,C)
        self.assertEqual(r["duplicateRows"],1)
        self.assertEqual([x["status"]["row"] for x in r["fieldProvenance"][0]],[2,3])

    def test_conflicts_hold_entire_file(self):
        self.assertEqual(self.held(H,C,R)["quarantineReason"],"spreadsheet_change_conflict")
        self.held(H,R,R.replace("2027-06-01","2027-07-01"))

    def test_scope_and_po(self):
        h="Type;Statut;Ancienne date;Spectacle;Lieu;Commune"
        c="Sortie;Annulée;2027-05-01;Fixture jeunesse;Salle A;Ville A"
        self.assertEqual(self.get(h,c,app=PO)["changes"][0]["oldEvent"]["kind"],"outing")
        self.held(h,c)
        self.held(H,C,app=PO)

    def test_ordinary_pipeline_still_blocks(self):
        r=normal.analyze(body("Type;Date;Groupe;Salle;Ville;Statut",
                              "Concert;2027-05-01;Fixture Alpha;Salle A;Ville A;Annulé"),GO)
        self.assertEqual(r["quarantineReason"],"event_change_unverified")
        self.assertEqual(r["events"],[])

    def test_no_missing_row_inheritance_or_unknown_column(self):
        self.held(H,C,C.replace("2027-05-01",""))
        self.held(H+";Inconnu",C+";x")
        self.held(H.replace("Date initiale","Date"),C)

    def test_active_cells_and_limits(self):
        self.held(H,C.replace("Fixture Alpha","=Fixture Alpha"))
        self.held(H,*([C]*21))


if __name__=="__main__":
    unittest.main()
