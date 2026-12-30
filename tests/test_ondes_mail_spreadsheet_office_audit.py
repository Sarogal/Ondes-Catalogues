import unittest
from unittest.mock import patch

from scripts import ondes_mail_spreadsheet_office_audit as audit
from tests.test_ondes_mail_workbook_changes import xlsx,ods,xls

GO="grossesondes"
PO="ptitesondes"


class OfficeAuditTests(unittest.TestCase):
    def test_csv_baseline_for_both_applications(self):
        for app in audit.FIXTURES:
            r=audit.compare(audit.csv_bytes(audit.FIXTURES[app]),"csv",app)
            self.assertEqual(r["status"],"matched",r)
            self.assertEqual(r["claims"],1)
            self.assertFalse(r["publicationAllowed"])

    def test_minimal_fixture_parity_all_workbook_formats(self):
        for app in audit.FIXTURES:
            for kind,make in (("xlsx",xlsx),("ods",ods),("xls",xls)):
                with self.subTest(app=app,kind=kind):
                    r=audit.compare(make(*audit.FIXTURES[app]),kind,app)
                    self.assertEqual(r["status"],"matched",r)

    def test_programme_matrix_all_formats_and_exact_provenance(self):
        for app,rows in audit.PROGRAMMES.items():
            for kind,make in (("csv",lambda *rows:audit.csv_bytes(rows)),
                              ("xlsx",xlsx),("ods",ods),("xls",xls)):
                with self.subTest(app=app,kind=kind):
                    data=make(*rows)
                    r=audit.compare(data,kind,app,scenario="programme")
                    self.assertEqual(r["status"],"matched",r)
                    self.assertEqual(r["claims"],2)
                    self.assertEqual(r["fieldProofs"],24 if app==GO else 27)
                    self.assertFalse(r["publicationAllowed"])
                    other=PO if app==GO else GO
                    self.assertEqual(audit.compare(data,kind,other,scenario="programme")["status"],"held")
                    self.assertEqual(audit.compare(data,kind,app)["status"],"held")
                    self.assertNotIn("Fixture Alpha",repr(r))
                    self.assertNotIn("Conte fictif",repr(r))

    def test_programme_different_date_or_missing_duplicate_not_parity(self):
        rows=audit.PROGRAMMES[GO]
        data=audit.csv_bytes(rows[:-1])
        self.assertEqual(audit.compare(data,"csv",GO,scenario="programme")["reason"],
                         "office_fixture_parity_mismatch")
        data=audit.csv_bytes(rows).replace(b"2027-05-08",b"2027-05-09")
        self.assertEqual(audit.compare(data,"csv",GO,scenario="programme")["reason"],
                         "office_fixture_parity_mismatch")

    def test_programme_audit_distinguishes_unavailable_and_held(self):
        def generate(producer,kind,app,directory,*,scenario):
            self.assertEqual(scenario,"programme")
            if producer=="stdlib":
                return audit.csv_bytes(audit.PROGRAMMES[app])
            if producer=="openpyxl":
                return xlsx(*audit.PROGRAMMES[app])
            if producer=="libreoffice":
                return b"invalid"
            raise ModuleNotFoundError("optional")
        with patch.object(audit,"generate",side_effect=generate):
            r=audit.audit(scenario="programme")
        self.assertEqual(r["scenario"],"programme")
        self.assertEqual(r["status"],"incomplete")
        self.assertEqual(len(r["cases"]),12)
        self.assertEqual(sum(c["status"]=="matched" for c in r["cases"]),4)
        self.assertEqual(sum(c["status"]=="held" for c in r["cases"]),6)
        self.assertEqual(sum(c["status"]=="unavailable" for c in r["cases"]),2)
        self.assertEqual(r["productionWrites"],0)
        self.assertFalse(r["sandboxCertified"])
        self.assertNotIn("Fixture Alpha",repr(r))
        self.assertEqual(audit.compare(b"invalid","csv",GO,scenario="unknown")["status"],"held")
        with self.assertRaisesRegex(ValueError,"office_fixture_scenario"):
            audit.audit(scenario="unknown")

    def test_quarterly_matrix_and_worker_at_legacy_csv_limit(self):
        from scripts import ondes_mail_spreadsheet_worker as worker
        from scripts import ondes_mail_csv_research as csv_reader
        for app,rows in audit.QUARTERLY.items():
            self.assertEqual(len(rows),csv_reader.MAX_ROWS)
            self.assertEqual(len(set(rows[1:])),18)
            for kind,make in (("csv",lambda *r:audit.csv_bytes(r)),
                              ("xlsx",xlsx),("ods",ods),("xls",xls)):
                with self.subTest(app=app,kind=kind):
                    data=make(*rows)
                    r=audit.compare(data,kind,app,scenario="trimestre")
                    self.assertEqual(r["status"],"matched",r)
                    expected=180 if app==GO else 200
                    self.assertEqual((r["claims"],r["fieldProofs"]),(18,expected))
                    self.assertFalse(r["publicationAllowed"])
                    mode="spreadsheet:"+kind+":"+app+":discovery"
                    raw=worker.encode(worker.research(mode,data))
                    result=worker.validate(raw,mode,data)
                    self.assertEqual(result["status"],"review",result["reason"])
                    self.assertEqual((result["claims"],result["fieldProofs"]),(18,expected))
                    self.assertFalse(result["publicationAllowed"])
                    self.assertNotIn("Fixture Alpha",raw)
                    self.assertNotIn("Conte fictif",raw)
                    other=PO if app==GO else GO
                    wrong=worker.research("spreadsheet:"+kind+":"+other+":discovery",data)
                    self.assertEqual(wrong["status"],"held")
                    self.assertIsNone(wrong["extractionDigest"])

    def test_quarterly_independent_event_values_and_duplicate_coordinates(self):
        from scripts import ondes_mail_csv_research as csv_reader
        for app,rows in audit.QUARTERLY.items():
            result=csv_reader.analyze(audit.csv_bytes(rows),app)
            self.assertEqual(result["classification"],"structured_research",result)
            self.assertEqual(result["duplicateBlocks"],2)
            events=result["events"]
            origins=result["fieldProvenance"]
            self.assertEqual(len(events),18)
            self.assertEqual(len(origins),18)
            self.assertEqual([e["date"] for e in events],[row[1] for row in rows[1:19]])
            for i,(event,row,group) in enumerate(zip(events,rows[1:19],origins)):
                self.assertEqual((event["venue"],event["city"]),(row[3],row[4]))
                physical=[i+2]+([20] if i==0 else [21] if i==17 else [])
                self.assertEqual([origin["date"]["row"] for origin in group],physical)
                for origin,number in zip(group,physical):
                    self.assertEqual(origin["date"],{"sheetIndex":1,"row":number,"column":2})
                    self.assertEqual(origin["venue"],{"sheetIndex":1,"row":number,"column":4})
                    self.assertEqual(origin["city"],{"sheetIndex":1,"row":number,"column":5})
                    price_column=7 if app==GO else 8
                    self.assertEqual(origin["priceCents"],
                                     {"sheetIndex":1,"row":number,"column":price_column})
                    self.assertEqual(origin["currency"],origin["priceCents"])
                self.assertFalse(event["publicationAllowed"])
                if app==GO:
                    self.assertEqual(event["artists"],row[2].split(" + "))
                    self.assertEqual(event["address"],row[7])
                    self.assertEqual(event["priceCents"],
                                     {"15.50 €":1550,"20 €":2000,"Gratuit":0}[row[6]])
                else:
                    self.assertEqual(event["title"],row[2])
                    self.assertEqual(event["reservationMode"],
                                     {"Sans réservation":"not_required","Conseillée":"recommended",
                                      "Obligatoire":"required"}[row[8]])
                    self.assertEqual(event["priceCents"],
                                     {"Gratuit":0,"8 €":800,"5.50 €":550}[row[7]])

    def test_quarterly_loss_conflict_and_csv_overflow(self):
        from scripts import ondes_mail_csv_research as csv_reader
        for app,rows in audit.QUARTERLY.items():
            self.assertEqual(audit.compare(audit.csv_bytes(rows[:-1]),"csv",app,
                                           scenario="trimestre")["reason"],
                             "office_fixture_parity_mismatch")
            overflow_rows=rows+(rows[1],)*(csv_reader.DISCOVERY_MAX_ROWS-len(rows)+1)
            overflow=csv_reader.analyze(audit.csv_bytes(overflow_rows),app)
            self.assertEqual(overflow["quarantineReason"],"csv_limit")
            self.assertEqual(overflow["events"],[])
            wrong=list(rows[-1])
            wrong[6 if app==GO else 7]="99 €"
            for kind,make in (("csv",lambda *r:audit.csv_bytes(r)),
                              ("xlsx",xlsx),("ods",ods),("xls",xls)):
                r=audit.compare(make(*rows[:-1],tuple(wrong)),kind,app,scenario="trimestre")
                self.assertEqual(r["status"],"held")
                self.assertEqual((r["claims"],r["fieldProofs"]),(0,0))
                self.assertFalse(r["publicationAllowed"])

    def test_unrecognized_bytes_held_at_container(self):
        for kind,stage in (("xlsx","zip"),("ods","zip"),("xls","cfb")):
            r=audit.compare(b"invalid",kind,GO)
            self.assertEqual((r["status"],r["stage"]),("held",stage))
            self.assertEqual(r["claims"],0)

    def test_equal_counts_but_other_content_not_parity(self):
        data=audit.csv_bytes(audit.FIXTURES[GO]).replace(b"Fixture Alpha",b"Fixture Beta")
        r=audit.compare(data,"csv",GO)
        self.assertEqual(r["reason"],"office_fixture_parity_mismatch")
        self.assertEqual(r["claims"],0)

    def test_missing_generators_visible_and_no_install(self):
        def generate(producer,kind,app,directory):
            if producer=="stdlib":
                return audit.csv_bytes(audit.FIXTURES[app])
            raise ModuleNotFoundError("optional")
        with patch.object(audit,"generate",side_effect=generate):
            r=audit.audit()
        self.assertEqual(r["status"],"incomplete")
        self.assertEqual(len(r["cases"]),12)
        self.assertEqual(sum(c["status"]=="matched" for c in r["cases"]),2)
        self.assertEqual(sum(c["status"]=="unavailable" for c in r["cases"]),10)
        self.assertFalse(r["sandboxCertified"])
        self.assertNotIn("Fixture Alpha",repr(r))

    def test_generator_failure_held_without_exception_details(self):
        with patch.object(audit,"generate",side_effect=RuntimeError("private path")):
            r=audit.audit()
        self.assertEqual(r["status"],"incomplete")
        self.assertTrue(all(c["status"]=="held" for c in r["cases"]))
        self.assertNotIn("private path",repr(r))


if __name__=="__main__":
    unittest.main()
