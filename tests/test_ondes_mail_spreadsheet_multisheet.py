"""Synthetic multi-sheet security and physical provenance regression tests."""
import unittest
from unittest.mock import patch

from scripts import ondes_mail_xlsx_cells as cells
from scripts import ondes_mail_xlsx_typed as xlsx
from scripts import ondes_mail_ods_cells as ods
from scripts import ondes_mail_xls_cells as xls
from scripts import ondes_mail_spreadsheet_events as events
from scripts import ondes_mail_spreadsheet_worker as worker
from tests.test_ondes_mail_xlsx_cells import fixture
from tests.test_ondes_mail_spreadsheet_events import row,sheet
from tests.test_ondes_mail_ods_cells import package,cell,row as orow,sheet as osheet
from tests.test_ondes_mail_xls_cells import book,label

GO="grossesondes"
PO="ptitesondes"


def make_xlsx(first,second):
    # fixture's default workbook lists sheet2 before sheet1.
    return fixture(sheet1=sheet(*(row(i,r) for i,r in enumerate(second,1))),
                   sheet2=sheet(*(row(i,r) for i,r in enumerate(first,1))))


def make_ods(first,second):
    return package("".join(osheet(*(orow(*(cell(v) for v in r)) for r in rows),
                                  name="Fixture "+name)
                           for rows,name in ((first,"A"),(second,"B"))))


def make_xls(first,second):
    strings=[]
    sheets=[]
    for rows in (first,second):
        records=[]
        for i,r in enumerate(rows):
            for j,v in enumerate(r):
                records.append(label(i,j,len(strings)))
                strings.append(v)
        sheets.append(b"".join(records))
    return book(sheets,strings)


FORMATS=(("xlsx",make_xlsx,xlsx.read),("ods",make_ods,ods.read),("xls",make_xls,xls.read))


class MultiSheetTests(unittest.TestCase):
    def test_split_restrictions_and_privacy_fail_closed(self):
        for kind,make,read in FORMATS:
            for a,b,reason in (
                    ("usage","interne","restricted_notice"),
                    ("ne pas","publier","restricted_notice"),
                    ("date de","naissance","child_privacy_risk"),
                    ("photo","nominative","child_privacy_risk"),
                    ("06 12 34","56 78","personal_contact_risk"),
                    ("report","du","event_change_unverified")):
                for change in (False,True):
                    # The change-specific reader must retain exact status
                    # tokens only, not waive privacy at sheet boundaries.
                    with self.subTest(kind=kind,reason=reason,change=change):
                        result=read(make(((a,),),((b,),)),_change_research=change)
                        self.assertEqual(result["quarantineReason"],reason,result)
                        self.assertEqual(result["sheets"],[])
                        self.assertFalse(result["publicationAllowed"])

    def test_expanded_text_budget_counts_repeated_references(self):
        sample={"sheetIndex":1,"cells":[{"kind":"text","value":"Fixture"}]*3}
        with patch.object(cells,"MAX_TEXT",23):
            cells.guard_workbook([sample],{})
            with self.assertRaisesRegex(cells.Held,"xlsx_limit"):
                cells.guard_workbook([sample,sample],{})
        # Shared strings are decoded only once, but physical repetition
        # can exceed the same bounded aggregate scan budget.
        # fixture() itself wraps the supplied <si> in the SST root.
        shared='<si><t>Fixture</t></si>'
        data=fixture(sheet1='<sheetData><row r="1">'+
                     ''.join('<c r="'+col+'1" t="s"><v>0</v></c>' for col in "ABCD")+
                     '</row></sheetData>',shared=shared)
        # 4 * 7 text characters + 3 separators = 31. The stored string
        # and sheet name are smaller than either patched limit.
        with patch.object(cells,"MAX_TEXT",31):
            accepted=cells.read(data)
        self.assertEqual(accepted["classification"],"private_cell_research",
                         accepted["quarantineReason"])
        self.assertEqual([item["value"] for item in accepted["sheets"][0]["cells"]],
                         ["Fixture"]*4)
        self.assertFalse(accepted["publicationAllowed"])
        with patch.object(cells,"MAX_TEXT",30):
            result=cells.read(data)
        self.assertEqual(result["quarantineReason"],"xlsx_limit")
        self.assertEqual(result["sheets"],[])
        self.assertFalse(result["publicationAllowed"])

        # BIFF8 can also reference the same SST entry four times.
        # The physical expanded text budget is independent of the format.
        from scripts import ondes_mail_xls_cells as legacy
        binary=book([b"".join(label(0,i,0) for i in range(4))],["Fixture"],total=4)
        with patch.object(cells,"MAX_TEXT",31):
            accepted=legacy.read(binary)
        self.assertEqual(accepted["classification"],"private_typed_cell_research",
                         accepted["quarantineReason"])
        self.assertEqual([item["value"] for item in accepted["sheets"][0]["cells"]],
                         ["Fixture"]*4)
        with patch.object(cells,"MAX_TEXT",30):
            result=legacy.read(binary)
        self.assertEqual(result["quarantineReason"],"xlsx_limit")
        self.assertEqual(result["sheets"],[])
        self.assertFalse(result["publicationAllowed"])

    def test_two_visible_sheets_keep_distinct_physical_origins(self):
        for kind,make,read in FORMATS:
            for app,header,first,second in (
                (GO,("Type","Date","Groupe","Salle","Ville"),
                 ("Concert","2027-04-03","Fixture Alpha","Salle A","Ville A"),
                 ("Concert","2027-05-07","Fixture Beta","Salle B","Ville B")),
                (PO,("Type","Date","Titre","Lieu","Commune"),
                 ("Sortie","2027-04-03","Conte fictif","Salle A","Ville A"),
                 ("Sortie","2027-05-07","Atelier fictif","Salle B","Ville B"))):
                with self.subTest(kind=kind,app=app):
                    data=make((header,first),(header,second,first))
                    typed=read(data)
                    self.assertEqual(typed["classification"],"private_typed_cell_research",
                                     typed["quarantineReason"])
                    result=events.analyze_typed(typed,app)
                    self.assertEqual(result["classification"],"structured_research",result)
                    self.assertEqual([e["date"] for e in result["events"]],
                                     [first[1],second[1]])
                    self.assertEqual(result["duplicateRows"],1)
                    self.assertEqual([o["date"] for o in result["fieldProvenance"][0]],
                                     [{"sheetIndex":1,"row":2,"column":2},
                                      {"sheetIndex":2,"row":3,"column":2}])
                    self.assertEqual(result["fieldProvenance"][1][0]["date"],
                                     {"sheetIndex":2,"row":2,"column":2})
                    mode="spreadsheet:"+kind+":"+app+":discovery"
                    raw=worker.encode(worker.research(mode,data))
                    report=worker.validate(raw,mode,data)
                    self.assertEqual((report["status"],report["claims"],report["fieldProofs"]),
                                     ("review",2,15))
                    self.assertFalse(report["publicationAllowed"])
                    # A second sheet may never silently replace a first.
                    wrong=list(first)
                    wrong[2]="Fixture conflict"
                    bad=make((header,first),(header,tuple(wrong)))
                    conflict=events.analyze_typed(read(bad),app)
                    if app==GO:
                        self.assertEqual(conflict["quarantineReason"],"spreadsheet_slot_conflict")
                        self.assertEqual(conflict["events"],[])
                    else:
                        # Different titles are different PO identities.
                        self.assertEqual(len(conflict["events"]),2)


if __name__=="__main__":
    unittest.main()
