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
