"""Campaign protocol tests; do not install or launch office producers."""
import unittest
from unittest.mock import patch

from scripts import ondes_mail_spreadsheet_capacity_audit as audit
from scripts import ondes_mail_spreadsheet_office_audit as office
from tests.test_ondes_mail_workbook_changes import xlsx


class NativeCapacityAuditTests(unittest.TestCase):
    def test_complete_plan_and_missing_producers(self):
        statuses={"stdlib":"reference","openpyxl":"unavailable",
                  "xlsxwriter":"unsupported","libreoffice":"held"}
        with patch.object(audit,"producer_status",return_value=statuses), \
                patch.object(office,"generate",wraps=office.generate) as generate:
            r=audit.run()
        self.assertEqual(len(r["cases"]),24)
        self.assertEqual((r["matched"],r["nativeMatched"],r["nativeTotal"]),(4,0,20))
        self.assertEqual(generate.call_count,4)
        self.assertEqual({c["status"] for c in r["cases"]},
                         {"matched","unavailable","unsupported","held"})
        self.assertEqual(r["status"],"incomplete")
        self.assertEqual(r["productionWrites"],0)
        self.assertFalse(r["sandboxCertified"])
        self.assertFalse(r["publicationAllowed"])

    def test_reference_case_checks_physical_values_and_dates(self):
        for scenario in audit.SCENARIOS:
            for app,rows in office.SCENARIOS[scenario].items():
                with self.subTest(scenario=scenario,app=app):
                    data=xlsx(*rows)
                    r=audit.check_case(data,scenario,app,"openpyxl","xlsx")
                    self.assertEqual(r["status"],"matched",r)
                    self.assertEqual(r["claims"],36 if scenario=="semestre" else 72)
                    self.assertEqual(r["fieldProofs"],(360 if app==audit.GO else 400)*
                                     (1 if scenario=="semestre" else 2))
                    # Same synthetic text dates are NOT evidence of Calc dates.
                    held=audit.check_case(data,scenario,app,"libreoffice","xlsx")
                    self.assertEqual((held["status"],held["stage"],held["reason"]),
                                     ("held","native_dates","capacity_date_mismatch"))
                    self.assertEqual((held["claims"],held["fieldProofs"]),(0,0))
                    self.assertFalse(held["publicationAllowed"])

    def test_wrong_content_and_wrong_scope_fail_closed(self):
        data=office.csv_bytes(office.ANNUAL[audit.GO])
        for app,payload in ((audit.PO,data),(audit.GO,b"invalid")):
            r=audit.check_case(payload,"annee",app,"stdlib","csv")
            self.assertEqual(r["status"],"held")
            self.assertEqual((r["claims"],r["fieldProofs"]),(0,0))
            self.assertFalse(r["publicationAllowed"])
            self.assertNotIn("Fixture Alpha",repr(r))

    def test_generator_error_and_full_plan_exit_status(self):
        statuses={p:"reference" for p,_ in office.PRODUCERS}
        with patch.object(audit,"producer_status",return_value=statuses), \
                patch.object(office,"generate",side_effect=RuntimeError("private path")):
            r=audit.run()
        self.assertEqual((r["matched"],r["nativeMatched"]),(0,0))
        self.assertEqual(len(r["cases"]),24)
        self.assertTrue(all(c["reason"]=="capacity_generator_held" for c in r["cases"]))
        self.assertNotIn("private path",repr(r))
        with patch.object(audit,"run",return_value=r),patch("builtins.print"):
            self.assertEqual(audit.main(),1)
        with patch.object(audit,"run",return_value={"status":"matched"}),patch("builtins.print"):
            self.assertEqual(audit.main(),0)
