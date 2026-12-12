"""Fixed geometry references and simulated candidate; no dependency install."""
import unittest
from unittest.mock import patch

from scripts import ondes_mail_calamine_geometry_audit as audit


class CalamineGeometryAuditTests(unittest.TestCase):
    def test_reference_matrix_and_exact_comparison(self):
        cases=list(audit.fixtures())
        self.assertEqual(len(cases),7)
        by_bytes={c[2]:(c[3],c[4]) for c in cases}
        with patch.object(audit.candidate,"dependency",return_value="reference"), \
                patch.object(audit,"read_grid",side_effect=by_bytes.__getitem__) as read:
            r=audit.run()
        self.assertEqual((r["status"],r["matched"]),("matched",7),r)
        self.assertEqual(read.call_count,7)
        for flag in ("blankRecordIdentityVerified","mergeTopologyVerifiedByCandidate",
                     "sandboxCertified","productionReady","publicationAllowed"):
            self.assertFalse(r[flag])
        self.assertEqual(r["productionWrites"],0)
        self.assertNotIn("Fixture Alpha",repr(r))

    def test_candidate_cannot_shift_fill_or_reorder_cells(self):
        for case in audit.fixtures():
            name,kind,data,count,expected=case
            for variant in ((count+1,expected),(count,expected[::-1]),
                            (count,expected+[(1,250,64,"Extra")]),
                            (count,[(s,r+1,c,v) for s,r,c,v in expected])):
                with self.subTest(case=name),patch.object(audit,"read_grid",return_value=variant):
                    self.assertEqual(audit.check_case(*case)["status"],"held")

    def test_no_candidate_on_bad_reference_or_unavailable_dependency(self):
        case=next(iter(audit.fixtures()))
        with patch.object(audit,"read_grid") as read:
            r=audit.check_case(case[0],case[1],b"bad fixture",*case[3:])
        self.assertEqual(r["status"],"held")
        read.assert_not_called()
        with patch.object(audit.candidate,"dependency",return_value="unavailable"), \
                patch.object(audit,"fixtures") as fixtures:
            r=audit.run()
        self.assertEqual((r["status"],r["matched"]),("blocked",0))
        fixtures.assert_not_called()
