"""Synthetic-only worker/result binding; sandbox launcher doubled."""
import copy
import unittest
from unittest.mock import patch

from scripts import ondes_mail_documents as documents
from scripts import ondes_mail_spreadsheet_worker as worker
from scripts import ondes_mail_spreadsheet_proofs as proof
from scripts import ondes_mail_spreadsheet_qualification as qualification
from scripts import ondes_mail_csv_research as csv_reader
from tests.test_ondes_mail_spreadsheet_proofs import NOW
import test_ondes_mail_spreadsheet_cross_stage as stages
import test_ondes_mail_spreadsheet_qualification as snapshots

GO=stages.GO
MODE="spreadsheet:csv:grossesondes:discovery"


def emulate(mode,data):
    return worker.encode(worker.research(mode,data))


class WorkerBindingTests(unittest.TestCase):
    def setUp(self):
        self.case=snapshots.QualificationTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.db=self.case.go.db
        self.key=snapshots.KEY
        self.source,self.data=stages.source("csv",stages.GO_HEADER,stages.GO_ROW)

    def put(self,bound=True,source=None,mode="discovery"):
        return proof.record(self.db,GO,self.key,source or self.source,
                            uid=1,mode=mode,now=NOW,worker_bound=bound)

    def replay(self,bound=True):
        return proof.replay(self.db,GO,self.key,self.source,
                            uid=1,mode="discovery",now=NOW,worker_bound=bound)

    def preview(self,bound=True):
        return qualification.preview(self.db,GO,self.key,self.source,uid=1,
                                     mode="discovery",now=NOW,today=snapshots.TODAY,
                                     snapshots=self.case.snapshots(GO),worker_bound=bound)

    def rows(self):
        return self.db.execute("SELECT id,payload,tag,expires FROM fixture_spreadsheet_proofs").fetchall()

    def test_exact_concordance_record_replay_preview(self):
        with patch.object(documents,"sandbox_output",side_effect=emulate) as launch:
            r=self.put()
            self.assertEqual(r["status"],"simulated",r)
            self.assertTrue(r["workerConcordanceVerified"])
            self.assertTrue(self.replay()["workerConcordanceVerified"])
            p=self.preview()
            self.assertTrue(p["workerConcordanceVerified"],p)
            self.assertEqual(p["diagnostics"]["concertExactBillSlotHints"],1)
            self.assertEqual(self.put()["duplicateBatches"],1)
        self.assertEqual(launch.call_count,4)
        self.assertEqual(len(self.rows()),1)
        payload=self.rows()[0][1]
        report=worker.research(MODE,self.data)
        for key in ("digest","extractionDigest"):
            self.assertNotIn(report[key].encode(),payload)
        self.assertNotIn(b"Local Band",payload)
        self.assertFalse(r["receiptVerified"])
        self.assertFalse(p["publicationAllowed"])

    def test_legacy_proof_cannot_substitute_for_bound_proof(self):
        self.assertFalse(self.put(False)["workerConcordanceVerified"])
        with patch.object(documents,"sandbox_output",side_effect=emulate):
            self.assertEqual(self.replay()["status"],"held")
            self.assertEqual(self.preview()["status"],"held")
            self.assertEqual(self.put()["newBatches"],1)
        self.assertEqual(len(self.rows()),2)
        self.assertFalse(self.replay(False)["workerConcordanceVerified"])

    def test_equal_counts_different_claim_or_coordinate_held(self):
        original=csv_reader.analyze(self.data,GO)
        for field in ("claim","coordinate"):
            altered=copy.deepcopy(original)
            if field=="claim":
                altered["events"][0]["artists"]=["Other Fixture"]
            else:
                altered["fieldProvenance"][0][0]["artists"]["column"]=4
            report=worker.research(MODE,self.data)
            report["extractionDigest"]=worker.extraction_digest(MODE,self.data,altered)
            with patch.object(documents,"sandbox_output",return_value=worker.encode(report)):
                r=self.put()
            self.assertEqual(r["reason"],"spreadsheet_worker_extraction_conflict")
            self.assertEqual(self.rows(),[])

    def test_unavailable_worker_does_not_run_host_reader(self):
        with patch.object(documents,"sandbox_output",side_effect=ValueError("held")), \
             patch.dict(proof.READERS["discovery"],{"csv":lambda *_: self.fail("host fallback")}):
            self.assertEqual(self.put()["reason"],"spreadsheet_worker_held")
        self.assertEqual(self.rows(),[])

    def test_forged_digest_and_missing_digest(self):
        report=worker.research(MODE,self.data)
        for value in (None,"invalid"):
            with self.assertRaises(ValueError):
                worker.validate(worker.encode({**report,"extractionDigest":value}),MODE,self.data)
        with patch.object(documents,"sandbox_output",
                          return_value=worker.encode({**report,"extractionDigest":"0"*64})):
            self.assertEqual(self.put()["status"],"held")
        self.assertEqual(self.rows(),[])

    def test_replay_and_preview_reject_changed_extraction(self):
        with patch.object(documents,"sandbox_output",side_effect=emulate):
            self.assertEqual(self.put()["status"],"simulated")
        before=self.rows()
        report=worker.research(MODE,self.data)
        with patch.object(documents,"sandbox_output",
                          return_value=worker.encode({**report,"extractionDigest":"0"*64})):
            self.assertEqual(self.replay()["status"],"held")
            self.assertEqual(self.preview()["status"],"held")
        self.assertEqual(self.rows(),before)

    def test_changes_and_all_four_formats_bound(self):
        for kind in stages.BUILDERS:
            s,_=stages.source(kind,stages.CHANGE_HEADER,stages.CHANGE_ROW)
            with patch.object(documents,"sandbox_output",side_effect=emulate):
                r=self.put(source=s,mode="changes")
            self.assertEqual(r["status"],"simulated",r)
            self.assertTrue(r["workerConcordanceVerified"])
            self.assertFalse(r["mutationAllowed"])


if __name__=="__main__":
    unittest.main()
