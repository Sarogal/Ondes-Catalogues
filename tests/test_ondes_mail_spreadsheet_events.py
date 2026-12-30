import unittest
from xml.sax.saxutils import escape

from scripts import ondes_mail_spreadsheet_events as research
from tests.test_ondes_mail_xlsx_cells import fixture
from tests.test_ondes_mail_xlsx_typed import styled,xf,num

GO="grossesondes"
PO="ptitesondes"


def row(n,values):
    return f'<row r="{n}">'+''.join(
        f'<c r="{chr(65+i)}{n}" t="inlineStr"><is><t>{escape(v)}</t></is></c>'
        for i,v in enumerate(values) if v is not None)+"</row>"


def sheet(*rows):
    return "<sheetData>"+"".join(rows)+"</sheetData>"


HEADER=["Type","Date","Groupe","Salle","Ville"]
FIRST=["Concert","2027-05-01","Fixture Alpha","Salle A","Ville A"]


class SpreadsheetEventsTests(unittest.TestCase):
    def get(self,body,app=GO):
        r=research.analyze_xlsx(body,app)
        self.assertEqual(r["classification"],"structured_research",r["quarantineReason"])
        self.assertFalse(r["publicationAllowed"])
        return r

    def held(self,body,reason=None,app=GO):
        r=research.analyze_xlsx(body,app)
        self.assertEqual(r["classification"],"quarantined")
        self.assertEqual(r["events"],[])
        self.assertEqual(r["fieldProvenance"],[])
        if reason:
            self.assertEqual(r["quarantineReason"],reason)

    def test_explicit_headers_and_provenance(self):
        r=self.get(fixture(sheet1=sheet(row(2,HEADER),row(4,FIRST))))
        self.assertEqual(r["events"][0]["artists"],["Fixture Alpha"])
        self.assertEqual(r["fieldProvenance"][0][0]["artists"],
                         {"sheetIndex":1,"row":4,"column":3})

    def test_reordered_aliases_and_caption(self):
        r=self.get(fixture(sheet1=sheet(row(1,["Concerts"]),
            row(2,["Commune","Artiste","Nom de la salle","Date de début"]),
            row(3,["Ville A","Fixture Alpha","Salle A","01/05/2027"]))))
        self.assertEqual(r["events"][0]["date"],"2027-05-01")
        self.assertEqual(r["fieldProvenance"][0][0]["kind"]["row"],1)

    def test_po_and_separate_scope(self):
        b=fixture(sheet1=sheet(row(1,["Sorties"]),row(2,["Date","Spectacle","Lieu","Commune"]),
                               row(3,["2027-05-01","Fixture jeunesse","Salle A","Ville A"])))
        self.assertEqual(self.get(b,PO)["events"][0]["kind"],"outing")
        self.held(b,"kind_outside_scope",GO)

    def test_multiple_sheets_no_cross_join(self):
        one=sheet(row(1,HEADER),row(2,FIRST))
        other=sheet(row(1,HEADER),row(2,["Concert","2027-05-03","Fixture Beta","Salle B","Ville B"]))
        r=self.get(fixture(sheet1=one,sheet2=other))
        self.assertEqual([e["artists"] for e in r["events"]],[["Fixture Beta"],["Fixture Alpha"]])
        self.assertEqual([p[0]["artists"]["sheetIndex"] for p in r["fieldProvenance"]],[1,2])
        self.held(fixture(sheet1=one,sheet2=sheet(row(1,HEADER),row(2,FIRST[:-1]))),"incomplete_block")

    def test_duplicate_rows_across_sheets(self):
        one=sheet(row(1,HEADER),row(2,FIRST))
        r=self.get(fixture(sheet1=one,sheet2=one))
        self.assertEqual(r["duplicateRows"],1)
        self.assertEqual(len(r["fieldProvenance"][0]),2)

    def test_conflict_across_sheets(self):
        one=sheet(row(1,HEADER),row(2,FIRST))
        other=sheet(row(1,HEADER),row(2,FIRST[:2]+["Fixture Beta"]+FIRST[3:]))
        self.held(fixture(sheet1=one,sheet2=other),"spreadsheet_slot_conflict")

    def test_no_inheritance(self):
        self.held(fixture(sheet1=sheet(row(1,HEADER),row(2,FIRST),
                                      row(3,["Concert","2027-05-02","Fixture Beta",None,"Ville A"]))),
                  "incomplete_block")

    def test_header_diagnostics(self):
        for h,reason in ((HEADER[:-1]+["Inconnu"],"spreadsheet_header_unknown"),
                         (HEADER+["Commune"],"spreadsheet_header_ambiguous"),
                         (HEADER[1:],"spreadsheet_kind_required")):
            self.held(fixture(sheet1=sheet(row(1,h),row(2,FIRST))),reason)
        self.held(fixture(sheet1=sheet(row(1,HEADER),row(2,FIRST+["extra"]))),
                  "spreadsheet_unlabelled_cell")

    def test_native_date_time_price(self):
        h=row(1,HEADER+["Horaire","Tarif"])
        data=row(2,["Concert",None,"Fixture Alpha","Salle A","Ville A"]).replace("</row>",
                 num("B2",46000,1)+num("F2","0.75",2)+num("G2","15.50",3)+"</row>")
        # Preserve physical column order expected by the cell reader.
        data=data.replace(num("B2",46000,1),"").replace("</is></c>", "</is></c>"+num("B2",46000,1),1)
        custom='<numFmts><numFmt numFmtId="164" formatCode="0.00 &quot;€&quot;"/></numFmts>'
        r=self.get(styled(sheet(h,data),[xf(0),xf(14),xf(20),xf(164)],custom))
        e=r["events"][0]
        self.assertEqual((e["date"],e["time"],e["priceCents"]),("2025-12-09","18:00",1550))
        self.assertEqual(r["fieldProvenance"][0][0]["currency"]["column"],7)

    def test_datetime_column_and_conflict(self):
        h=row(1,["Type","Groupe","Salle","Ville","Date et heure"])
        data=row(2,["Concert","Fixture Alpha","Salle A","Ville A"]).replace("</row>",num("E2","46000.75",1)+"</row>")
        r=self.get(styled(sheet(h,data),[xf(0),xf(22)]))
        self.assertEqual(r["events"][0]["time"],"18:00")
        self.assertEqual(r["fieldProvenance"][0][0]["date"],r["fieldProvenance"][0][0]["time"])
        self.held(styled(sheet(row(1,["Type","Groupe","Salle","Ville","Date et heure","Horaire"]),data),
                         [xf(0),xf(22)]),"spreadsheet_header_ambiguous")

    def test_explicit_euro_header_only(self):
        data=row(2,FIRST).replace("</row>",num("F2","15.5")+"</row>")
        r=self.get(styled(sheet(row(1,HEADER+["Tarif (€)"]),data),None))
        self.assertEqual(r["events"][0]["priceCents"],1550)
        self.held(styled(sheet(row(1,HEADER+["Tarif"]),data),None),"spreadsheet_cell_type")

    def test_status_changes_held(self):
        for status in ("Annulé","Reporté","À confirmer"):
            self.held(fixture(sheet1=sheet(row(1,HEADER+["Statut"]),row(2,FIRST+[status]))))
        r=self.get(fixture(sheet1=sheet(row(1,HEADER+["Statut"]),row(2,FIRST+["Confirmé"]))))
        self.assertNotIn("status",r["events"][0])

    def test_ticket_url_presence_only(self):
        r=self.get(fixture(sheet1=sheet(row(1,HEADER+["Lien billetterie"]),
              row(2,FIRST+["https://example.org/ticket"]))))
        self.assertTrue(r["events"][0]["ticketUrlPresent"])
        self.assertNotIn("https://",str(r))

    def test_event_limit_and_empty_sheet(self):
        from unittest.mock import patch
        one=sheet(row(1,HEADER),row(2,FIRST),row(3,["Concert","2027-05-02","Fixture Beta","Salle B","Ville B"]))
        with patch.object(research,"MAX_EVENTS",1):
            self.held(fixture(sheet1=one),"spreadsheet_event_limit")
        self.held(fixture(sheet1=one,sheet2=sheet()),"spreadsheet_header_unknown")


if __name__=="__main__":
    unittest.main()
