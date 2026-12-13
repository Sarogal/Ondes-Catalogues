import unittest

from scripts import ondes_mail_spreadsheet_changes as changes
from scripts import ondes_mail_spreadsheet_events as events
from scripts import ondes_mail_xlsx_typed as typed
from tests.test_ondes_mail_xlsx_cells import fixture
from tests.test_ondes_mail_spreadsheet_events import row,sheet
from tests.test_ondes_mail_xlsx_typed import styled,xf,num
from tests.test_ondes_mail_ods_cells import package,cell,row as orow,sheet as osheet,val
from tests.test_ondes_mail_xls_cells import book,label

GO="grossesondes"
PO="ptitesondes"
H=["Type","Statut","Date initiale","Groupe","Salle","Ville","Nouvelle date"]
C=["Concert","Annulé","2027-05-01","Fixture Alpha","Salle A","Ville A",None]
R=["Concert","Reporté","2027-05-01","Fixture Alpha","Salle A","Ville A","2027-06-01"]


def xlsx(*rows):
    return fixture(sheet1=sheet(*(row(i,v) for i,v in enumerate(rows,1))))


def ods(*rows):
    return package(osheet(*(orow(*(cell(v) if v is not None else "<table:table-cell/>"
                                  for v in r)) for r in rows)))


def xls(*rows):
    values=[]
    records=[]
    for i,r in enumerate(rows):
        for j,v in enumerate(r):
            if v is not None:
                records.append(label(i,j,len(values)))
                values.append(v)
    return book([b"".join(records)],values)


FORMATS=((xlsx,changes.analyze_xlsx,events.analyze_xlsx),
         (ods,changes.analyze_ods,events.analyze_ods),
         (xls,changes.analyze_xls,events.analyze_xls))


class WorkbookChangesTests(unittest.TestCase):
    def get(self,fn,b,app=GO):
        r=fn(b,app)
        self.assertEqual(r["classification"],"private_change_research",r["quarantineReason"])
        self.assertFalse(r["mutationAllowed"])
        self.assertFalse(r["publicationAllowed"])
        return r

    def held(self,fn,b,app=GO):
        r=fn(b,app)
        self.assertEqual(r["classification"],"quarantined",r)
        self.assertEqual(r["changes"],[])
        self.assertEqual(r["fieldProvenance"],[])

    def test_exact_parity_all_formats_and_csv(self):
        csv_body=";".join(H)+"\n"+";".join(R)
        baseline=self.get(changes.analyze_csv,csv_body.encode())
        for make,fn,_ in FORMATS:
            r=self.get(fn,make(H,R))
            self.assertEqual(r["changes"],baseline["changes"])
            self.assertEqual(r["fieldProvenance"],baseline["fieldProvenance"])

    def test_cancel_and_default_readers_hold(self):
        for make,fn,normal in FORMATS:
            b=make(H,C)
            self.assertEqual(self.get(fn,b)["changes"][0]["change"],"cancel")
            self.assertEqual(normal(b,GO)["events"],[])

    def test_change_reader_contract_cannot_enter_discovery(self):
        b=xlsx(H,C)
        r=typed.read(b,_change_research=True)
        self.assertEqual(r["classification"],"private_change_typed_cell_research")
        self.assertEqual(events.analyze_typed(r,GO)["events"],[])

    def test_native_xlsx_dates(self):
        h=row(1,H)
        data=row(2,["Concert","Reporté",None,"Fixture Alpha","Salle A","Ville A",None])
        data=data.replace("</is></c>", "</is></c>",1)
        marker='<c r="D2"'
        data=data.replace(marker,num("C2",46000,1)+marker).replace("</row>",num("G2",46001,1)+"</row>")
        r=self.get(changes.analyze_xlsx,styled(sheet(h,data),[xf(0),xf(14)]))
        self.assertEqual(r["changes"][0]["oldEvent"]["date"],"2025-12-09")
        self.assertEqual(r["changes"][0]["newDate"],"2025-12-10")

    def test_native_ods_dates(self):
        h=orow(*map(cell,H))
        data=orow(cell("Concert"),cell("Reporté"),val("date",'office:date-value="2027-05-01"'),
                  cell("Fixture Alpha"),cell("Salle A"),cell("Ville A"),
                  val("date",'office:date-value="2027-06-01"'))
        r=self.get(changes.analyze_ods,package(osheet(h,data)))
        self.assertEqual(r["changes"][0]["newDate"],"2027-06-01")

    def test_privacy_and_change_outside_status(self):
        for make,fn,_ in FORMATS:
            for v in ("embargo","usage interne","fixture@example.org","Annulé","Concert reporté"):
                data=R.copy()
                data[3]=v
                self.held(fn,make(H,data))

    def test_no_implicit_or_same_new_date(self):
        for make,fn,_ in FORMATS:
            for v in (None,"2027-05-01","2027-02-30"):
                self.held(fn,make(H,R[:-1]+[v]))

    def test_scope_and_po(self):
        h=["Type","Statut","Date initiale","Spectacle","Lieu","Commune"]
        data=["Sortie","Annulée","2027-05-01","Fixture jeunesse","Salle A","Ville A"]
        for make,fn,_ in FORMATS:
            self.assertEqual(self.get(fn,make(h,data),PO)["changes"][0]["oldEvent"]["kind"],"outing")
            self.held(fn,make(h,data))

    def test_duplicates_and_conflicts(self):
        for make,fn,_ in FORMATS:
            r=self.get(fn,make(H,C,C))
            self.assertEqual(r["duplicateRows"],1)
            self.held(fn,make(H,C,R))

    def test_multisheet_conflict_and_provenance(self):
        s=sheet(row(1,H),row(2,C))
        b=fixture(sheet1=s,sheet2=s)
        r=self.get(changes.analyze_xlsx,b)
        self.assertEqual([o["status"]["sheetIndex"] for o in r["fieldProvenance"][0]],[1,2])
        self.held(changes.analyze_xlsx,fixture(sheet1=s,sheet2=sheet(row(1,H),row(2,R))))

    def test_no_merged_change_claims(self):
        s=sheet(row(1,H),row(2,C),row(3,["Concert","Annulé",None,"Fixture Beta","Salle B","Ville B",None]))
        s+='<mergeCells count="1"><mergeCell ref="C2:C3"/></mergeCells>'
        self.held(changes.analyze_xlsx,fixture(sheet1=s))

    def test_header_and_incomplete_rows(self):
        for make,fn,_ in FORMATS:
            self.held(fn,make(H,R,R[:3]+[None]+R[4:]))
            self.held(fn,make(H+["Inconnu"],R+["x"]))


if __name__=="__main__":
    unittest.main()
