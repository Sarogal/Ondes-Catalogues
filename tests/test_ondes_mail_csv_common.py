"""Cross-format adapter checks using synthetic documents only."""
import unittest

from scripts import ondes_mail_csv_research as csv
from scripts import ondes_mail_spreadsheet_events as common
from tests.test_ondes_mail_xlsx_cells import fixture
from tests.test_ondes_mail_spreadsheet_events import row,sheet
from tests.test_ondes_mail_ods_cells import package,cell,row as ods_row,sheet as ods_sheet

GO="grossesondes"
PO="ptitesondes"
HEADER=["Type","Date","Groupe","Salle","Ville","Horaire","Tarif (€)"]
DATA=["Concert","2027-05-01","Fixture Alpha","Salle A","Ville A","20:00","15,50"]


def csv_bytes(*rows):
    return "\n".join(";".join(r) for r in rows).encode("utf-8")


class CSVCommonTests(unittest.TestCase):
    def get(self,*rows,app=GO):
        r=csv.analyze(csv_bytes(*rows),app)
        self.assertEqual(r["classification"],"structured_research",r["quarantineReason"])
        self.assertFalse(r["publicationAllowed"])
        return r

    def held(self,*rows,app=GO):
        r=csv.analyze(csv_bytes(*rows),app)
        self.assertEqual(r["classification"],"quarantined")
        self.assertEqual(r["events"],[])
        self.assertEqual(r["rowProvenance"],[])
        self.assertEqual(r["fieldProvenance"],[])
        return r

    def test_exact_parity_csv_xlsx_ods(self):
        c=self.get(HEADER,DATA)
        x=common.analyze_xlsx(fixture(sheet1=sheet(row(1,HEADER),row(2,DATA))),GO)
        o=common.analyze_ods(package(ods_sheet(ods_row(*map(cell,HEADER)),
                                              ods_row(*map(cell,DATA)))),GO)
        for result in (x,o):
            self.assertEqual(result["classification"],"structured_research",
                             result["quarantineReason"])
            self.assertEqual(c["events"],result["events"])
            self.assertEqual(c["fieldProvenance"],result["fieldProvenance"])
        self.assertEqual(c["events"][0]["priceCents"],1550)

    def test_legacy_rows_and_new_coordinates(self):
        r=self.get(HEADER,DATA,DATA)
        self.assertEqual(r["duplicateBlocks"],1)
        self.assertEqual(r["rowProvenance"],[[2,3]])
        for i,origin in enumerate(r["fieldProvenance"][0],2):
            self.assertEqual(origin["artists"],{"sheetIndex":1,"row":i,"column":3})
            self.assertEqual(origin["priceCents"],origin["currency"])

    def test_common_aliases_and_reordered_columns(self):
        r=self.get(["Nom de la salle","Type d'événement","Commune","Artiste","Date de début"],
                   ["Salle A","Concert","Ville A","Fixture Alpha","2027-05-01"])
        self.assertEqual(r["events"][0]["artists"],["Fixture Alpha"])
        self.assertEqual(r["fieldProvenance"][0][0]["venue"]["column"],1)

    def test_explicit_datetime_text(self):
        r=self.get(["Type","Date et heure","Groupe","Salle","Ville"],
                   ["Concert","2027-05-01T20:30","Fixture Alpha","Salle A","Ville A"])
        e=r["events"][0]
        self.assertEqual((e["date"],e["time"]),("2027-05-01","20:30"))
        p=r["fieldProvenance"][0][0]
        self.assertEqual(p["date"],p["time"])

    def test_ambiguous_datetime_and_timezone(self):
        h=["Type","Date et heure","Groupe","Salle","Ville"]
        for value in ("2027-05-01","01/05 20:30","2027-05-01T20:30Z",
                      "2027-02-30T20:30"):
            self.held(h,["Concert",value,"Fixture Alpha","Salle A","Ville A"])
        self.held(h+["Heure"],["Concert","2027-05-01T20:30","Fixture Alpha","Salle A","Ville A","20:30"])

    def test_currency_not_inferred_without_header(self):
        self.held(HEADER[:-1]+["Tarif"],DATA)
        for value in ("15,555","1 500,00","15 USD","1e2"):
            self.held(HEADER,DATA[:-1]+[value])

    def test_po_scope_and_alias(self):
        h=["Type","Spectacle","Date","Lieu","Ville"]
        d=["Sortie","Fixture jeunesse","2027-05-01","Salle A","Ville A"]
        self.assertEqual(self.get(h,d,app=PO)["events"][0]["kind"],"outing")
        self.held(h,d,app=GO)

    def test_conflict_retains_no_proof(self):
        other=DATA.copy()
        other[2]="Fixture Beta"
        self.assertEqual(self.held(HEADER,DATA,other)["quarantineReason"],"html_slot_conflict")

    def test_status_and_restrictions(self):
        self.get(HEADER+["Statut"],DATA+["Confirmé"])
        for value in ("Annulé","Reporté","À confirmer","embargo"):
            self.held(HEADER+["Statut"],DATA+[value])

    def test_csv_discovery_row_budget_and_unchanged_structure(self):
        accepted=self.get(HEADER,*([DATA]*80))
        self.assertEqual(len(accepted["events"]),1)
        self.assertEqual(accepted["duplicateBlocks"],79)
        self.assertEqual(accepted["rowProvenance"],[list(range(2,82))])
        self.assertEqual(self.held(HEADER,*([DATA]*81))["quarantineReason"],
                         "csv_limit")
        self.held(HEADER,DATA[:-1])
        self.held(HEADER,DATA+["extra"])
        self.held(["Date","Groupe","Salle","Ville"],["2027-05-01","Fixture Alpha","Salle A","Ville A"])


if __name__=="__main__":
    unittest.main()
