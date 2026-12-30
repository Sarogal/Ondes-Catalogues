"""Candidate audit tests. No optional library required for normal CI."""
import datetime as dt
import unittest
from unittest.mock import patch

from scripts import ondes_mail_calamine_audit as audit
from scripts import ondes_mail_spreadsheet_office_audit as office
from scripts import ondes_mail_spreadsheet_capacity_audit as capacity


class CalamineAuditTests(unittest.TestCase):
    def reference_rows(self,case):
        _,kind,_,_,data,_,_=case
        typed=capacity.READERS[kind](data)
        rows=[]
        for cell in typed["sheets"][0]["cells"]:
            if cell["column"]==1:
                rows.append([])
            rows[-1].append(dt.date.fromisoformat(cell["value"])
                            if cell["kind"]=="date" else cell["value"])
        return rows

    def test_exact_fixture_matrix_without_optional_dependency(self):
        cases=list(audit.fixtures())
        self.assertEqual(len(cases),12)
        self.assertEqual(len({case[0] for case in cases}),12)
        self.assertEqual(sum(c[0].startswith("native_") for c in cases),6)
        by_bytes={case[4]:self.reference_rows(case) for case in cases}
        with patch.object(audit,"dependency",return_value="reference"), \
                patch.object(audit,"fixtures",return_value=iter(cases)), \
                patch.object(audit,"read_candidate",side_effect=by_bytes.__getitem__) as reader:
            r=audit.run()
        self.assertEqual((r["status"],r["matched"]),("matched",12),r)
        self.assertEqual(reader.call_count,12)
        self.assertFalse(r["productionReady"])
        self.assertFalse(r["sandboxCertified"])
        self.assertFalse(r["publicationAllowed"])
        self.assertEqual(r["productionWrites"],0)
        self.assertNotIn("Fixture Alpha",repr(r))

    def test_missing_or_unapproved_version_does_not_read_fixtures(self):
        for state in ("unavailable","unsupported","held"):
            with patch.object(audit,"dependency",return_value=state), \
                    patch.object(audit,"fixtures") as fixtures:
                result=audit.run()
            self.assertEqual((result["status"],result["matched"]),("blocked",0))
            fixtures.assert_not_called()

    def test_reference_rejection_precedes_candidate(self):
        case=list(audit.fixtures())[0]
        with patch.object(audit,"read_candidate") as reader:
            result=audit.check_case(*case[:4],b"bad fixture",*case[5:])
        self.assertEqual(result["status"],"held")
        self.assertEqual(result["cells"],0)
        reader.assert_not_called()

    def test_candidate_geometry_value_and_date_type_fail_closed(self):
        case=next(c for c in audit.fixtures() if c[0].startswith("native_xlsx_"))
        for change in ("missing","changed","string_date","time","extra"):
            rows=self.reference_rows(case)
            if change=="missing":
                rows.pop()
            elif change=="changed":
                rows[-1][-1]="different"
            elif change=="string_date":
                rows[1][1]=rows[1][1].isoformat()
            elif change=="time":
                rows[1][1]=dt.datetime.combine(rows[1][1],dt.time(1))
            else:
                rows[0].append("extra")
            with self.subTest(change=change),patch.object(audit,"read_candidate",return_value=rows):
                r=audit.check_case(*case)
            self.assertEqual((r["status"],r["cells"],r["claims"]),("held",0,0),r)

    def test_normalization_never_coerces_arbitrary_values(self):
        self.assertEqual(audit.normalize(dt.datetime(2027,1,1)),("date","2027-01-01"))
        self.assertEqual(audit.normalize("  a  "),("text","  a  "))
        for value in (True,1,1.0,None,dt.time(0),dt.datetime(2027,1,1,1)):
            with self.assertRaises(ValueError):
                audit.normalize(value)
