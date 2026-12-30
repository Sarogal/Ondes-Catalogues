"""Fixed discovery capacity probes; no native producer or live mail."""
import unittest

from scripts import ondes_mail_csv_research as csv_reader
from scripts import ondes_mail_spreadsheet_changes as changes
from scripts import ondes_mail_spreadsheet_office_audit as audit
from scripts import ondes_mail_spreadsheet_worker as worker
from tests.test_ondes_mail_workbook_changes import xlsx,ods,H,C
from tests.test_ondes_mail_xls_cells import book,label

GO="grossesondes"
PO="ptitesondes"


def compact_xls(*rows):
    # A single bounded SST with unique strings and exact reference count.
    values={}
    records=[]
    for i,row in enumerate(rows):
        for j,value in enumerate(row):
            index=values.setdefault(value,len(values))
            records.append(label(i,j,index))
    return book([b"".join(records)],tuple(values),total=len(records))


class SpreadsheetCapacityTests(unittest.TestCase):
    def test_synthetic_semester_and_annual_discovery_matrix(self):
        for scenario,quarters in (("semestre",2),("annee",4)):
            for app,rows in audit.SCENARIOS[scenario].items():
                expected=(18*quarters,(180 if app==GO else 200)*quarters)
                self.assertEqual(len(rows),20*quarters+1)
                self.assertEqual(len(set(rows[1:])),expected[0])
                for kind,make in (("csv",lambda *r:audit.csv_bytes(r)),
                                  ("xlsx",xlsx),("ods",ods),("xls",compact_xls)):
                    with self.subTest(scenario=scenario,app=app,kind=kind):
                        data=make(*rows)
                        result=audit.compare(data,kind,app,scenario=scenario)
                        self.assertEqual(result["status"],"matched",result)
                        self.assertEqual((result["claims"],result["fieldProofs"]),expected)
                        self.assertFalse(result["publicationAllowed"])
                        mode="spreadsheet:"+kind+":"+app+":discovery"
                        raw=worker.encode(worker.research(mode,data))
                        report=worker.validate(raw,mode,data)
                        self.assertEqual(report["status"],"review",report["reason"])
                        self.assertEqual((report["claims"],report["fieldProofs"]),expected)
                        self.assertFalse(report["publicationAllowed"])
                        self.assertFalse(report["mutationAllowed"])
                        self.assertLessEqual(len(raw),worker.MAX_RESPONSE)
                        for private in ("Fixture Alpha","Conte fictif","Salle A","Ville A"):
                            self.assertNotIn(private,raw)
                        other=PO if app==GO else GO
                        wrong=worker.research("spreadsheet:"+kind+":"+other+":discovery",data)
                        self.assertEqual(wrong["status"],"held")
                        self.assertEqual((wrong["claims"],wrong["fieldProofs"]),(0,0))
                        self.assertIsNone(wrong["extractionDigest"])

    def test_annual_physical_origins_and_last_row(self):
        for app,rows in audit.ANNUAL.items():
            r=csv_reader.analyze(audit.csv_bytes(rows),app)
            self.assertEqual(r["classification"],"structured_research",r)
            self.assertEqual(r["duplicateBlocks"],8)
            self.assertEqual(len(r["events"]),72)
            expected={}
            for index,row in enumerate(rows[1:],2):
                expected.setdefault(row[1],[]).append(index)
            self.assertEqual([e["date"] for e in r["events"]],list(expected))
            for event,origins in zip(r["events"],r["fieldProvenance"]):
                indices=expected[event["date"]]
                self.assertEqual([o["date"]["row"] for o in origins],indices)
                for o,index in zip(origins,indices):
                    self.assertEqual(o["date"],{"sheetIndex":1,"row":index,"column":2})
                    self.assertEqual(o["venue"],{"sheetIndex":1,"row":index,"column":4})
                    self.assertEqual(o["city"],{"sheetIndex":1,"row":index,"column":5})
            self.assertEqual(r["rowProvenance"][-1],[79,81])

    def test_annual_overflow_and_late_invalid_row_are_atomic(self):
        for app,rows in audit.ANNUAL.items():
            self.assertEqual(len(rows),csv_reader.DISCOVERY_MAX_ROWS)
            overflow=csv_reader.analyze(audit.csv_bytes(rows+(rows[1],)),app)
            self.assertEqual(overflow["quarantineReason"],"csv_limit")
            self.assertEqual(overflow["events"],[])
            self.assertEqual(overflow["fieldProvenance"],[])
            for value,field in (("=Fixture Alpha",2),("fixture@example.org",2),
                                ("",3),("99 €",6 if app==GO else 7)):
                bad=list(rows[-1])
                bad[field]=value
                data=audit.csv_bytes(rows[:-1]+(tuple(bad),))
                with self.subTest(app=app,field=field,value=value):
                    result=csv_reader.analyze(data,app)
                    self.assertEqual(result["classification"],"quarantined")
                    self.assertEqual(result["events"],[])
                    self.assertEqual(result["fieldProvenance"],[])
                    report=worker.research("spreadsheet:csv:"+app+":discovery",data)
                    self.assertEqual(report["status"],"held")
                    self.assertEqual((report["claims"],report["fieldProofs"]),(0,0))
                    self.assertIsNone(report["extractionDigest"])

    def test_change_csv_retains_legacy_row_budget(self):
        self.assertEqual(csv_reader.MAX_ROWS,21)
        header=H[:-1]
        cancellation=C[:-1]
        data=audit.csv_bytes([header]+[cancellation]*20)
        result=changes.analyze_csv(data,GO)
        self.assertEqual(result["classification"],"private_change_research",result)
        held=changes.analyze_csv(audit.csv_bytes([header]+[cancellation]*21),GO)
        self.assertEqual(held["classification"],"quarantined")
        self.assertEqual(held["quarantineReason"],"csv_limit")
        self.assertEqual(held["changes"],[])
        self.assertEqual(held["fieldProvenance"],[])
