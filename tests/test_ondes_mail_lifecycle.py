"""Synthetic-only lifecycle tests; no real mailbox or native parser."""
from email.message import EmailMessage
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_lifecycle as life
from test_ondes_mail_collector import Fake, GO, PO, KEY

NOW=1796731200
DUE=NOW+collector.REVIEW_DELAY
PDF=b"%PDF-1.7\nsynthetic-only"


def fixture(subject="Annonce",body="Concert punk 2027-05-01"):
    msg=EmailMessage()
    msg["From"]="Fixture <fiction@example.invalid>"
    msg["Subject"]=subject
    msg.set_content(body)
    msg.add_attachment(PDF,maintype="application",subtype="pdf",filename="press.pdf")
    return msg.as_bytes()


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)/"go.sqlite"
        self.db=collector.open_state(self.path,GO,KEY)
        self.addCleanup(self.db.close)
        self.raw=fixture()

    def scan(self,source,now=NOW):
        return collector.collect(source,self.db,GO,KEY,bootstrap="history",observed_at=now)

    def retry(self,source,now=DUE,reader=None,db=None):
        if reader is None:
            reader=Mock(return_value="Concert punk 2027-05-01")
        result=life.retry(db or self.db,GO,KEY,source,now=now,document_reader=reader)
        self.assertFalse(result["publicationAllowed"])
        self.assertTrue(result["simulationOnly"])
        self.assertNotIn("example.invalid",repr(result))
        return result

    def queue(self):
        return self.db.execute("SELECT due,attempts,status,reason FROM mail_review_queue").fetchall()

    def test_due_review_after_reopen_no_publication(self):
        source=Fake(8,{1:self.raw})
        self.scan(source)
        self.assertEqual(self.queue(),[(DUE,0,"pending","attachment_review")])
        other=collector.open_state(self.path,GO,KEY)
        try:
            reader=Mock(return_value="Concert punk 2027-05-01")
            source.reads.clear()
            self.assertEqual(self.retry(source,now=DUE-1,reader=reader,db=other)["reviewed"],0)
            reader.assert_not_called()
            self.assertEqual(self.retry(source,reader=reader,db=other)["reviewed"],1)
            self.assertEqual(source.reads,[1])
            reader.assert_called_once()
            self.assertEqual(self.retry(source,reader=reader,db=other)["reviewed"],0)
        finally:
            other.close()
        self.assertEqual(self.queue()[0][2:],("reviewed","private_review_only"))
        hint=self.db.execute("SELECT hint FROM observations").fetchone()[0]
        self.assertIn("attachment_review",hint)
        self.assertNotIn("private_review_only",hint)

    def test_restricted_body_never_queued_and_document_embargo_terminal(self):
        restricted=fixture("Sous embargo")
        source=Fake(8,{1:restricted,2:self.raw})
        self.scan(source)
        self.assertEqual(len(self.queue()),1)
        reader=Mock(return_value="Concert sous embargo 2027-05-01")
        source.reads.clear()
        result=self.retry(source,reader=reader)
        self.assertEqual(result["terminalHeld"],1)
        self.assertEqual(source.reads,[2])
        self.assertEqual(self.queue()[0][2:],("held","restricted_notice"))
        self.assertEqual(self.retry(source,now=DUE+86400,reader=reader)["reviewed"],0)
        reader.assert_called_once()

    def test_fingerprint_mismatch_and_epoch_guard(self):
        self.scan(Fake(8,{1:self.raw}))
        different=Fake(9,{1:self.raw})
        reader=Mock()
        self.assertEqual(self.retry(different,reader=reader)["status"],"epoch_not_ready")
        self.assertEqual(different.reads,[])
        changed=Fake(8,{1:fixture("Nouvelle version")})
        self.assertEqual(self.retry(changed,reader=reader)["terminalHeld"],1)
        self.assertEqual(self.queue()[0][3],"message_fingerprint_mismatch")
        reader.assert_not_called()

    def test_epoch_rescan_recovers_reference_without_new_duplicate_queue(self):
        self.scan(Fake(8,{1:self.raw}))
        next_source=Fake(9,{7:self.raw})
        self.assertEqual(self.scan(next_source,now=NOW+100)["duplicates"],1)
        self.assertEqual(len(self.queue()),1)
        next_source.reads.clear()
        self.assertEqual(self.retry(next_source)["reviewed"],1)
        self.assertEqual(next_source.reads,[7])

    def test_retry_backoff_and_terminal_limit(self):
        source=Fake(8,{1:self.raw})
        self.scan(source)
        reader=Mock(side_effect=RuntimeError("private secret"))
        now=DUE
        for attempt in range(1,life.MAX_ATTEMPTS+1):
            result=self.retry(source,now=now,reader=reader)
            due,count,status,reason=self.queue()[0]
            self.assertEqual(count,attempt)
            if attempt<life.MAX_ATTEMPTS:
                self.assertEqual(result["deferred"],1)
                self.assertEqual(status,"pending")
                self.assertEqual(self.retry(source,now=due-1,reader=reader)["deferred"],0)
                now=due
            else:
                self.assertEqual(result["terminalHeld"],1)
                self.assertEqual((status,reason),("held","retry_limit"))
        self.assertEqual(reader.call_count,life.MAX_ATTEMPTS)

    def test_purge_detail_but_preserve_dedup_checkpoint_and_evidence(self):
        self.scan(Fake(8,{1:self.raw}))
        self.db.execute("CREATE TABLE mail_evidence_receipts (fixture TEXT)")
        self.db.execute("INSERT INTO mail_evidence_receipts VALUES ('untouched')")
        self.db.commit()
        self.assertEqual(life.purge(self.db,GO,KEY,now=NOW+life.RETENTION_SECONDS-1)["expiredObservations"],0)
        result=life.purge(self.db,GO,KEY,now=NOW+life.RETENTION_SECONDS)
        self.assertEqual(result["status"],"completed")
        self.assertEqual(result["expiredObservations"],1)
        self.assertEqual(result["expiredReceipts"],1)
        self.assertEqual(result["expiredReviewRows"],1)
        self.assertEqual(result["mailDeleted"],0)
        self.assertEqual(self.queue(),[])
        self.assertEqual(self.db.execute("SELECT hint FROM observations").fetchone()[0],life.TOMBSTONE)
        self.assertEqual(self.db.execute("SELECT fixture FROM mail_evidence_receipts").fetchone()[0],"untouched")
        self.assertEqual(dict(self.db.execute("SELECT name,value FROM meta"))["cursor"],"1")
        self.assertEqual(self.db.execute("SELECT count(*) FROM epochs").fetchone()[0],1)
        self.assertEqual(self.scan(Fake(9,{3:self.raw}),now=NOW+life.RETENTION_SECONDS+1)["duplicates"],1)
        self.assertEqual(self.queue(),[])

    def test_wrong_app_or_key_never_reads_or_purges(self):
        source=Fake(8,{1:self.raw})
        self.scan(source)
        source.reads.clear()
        for app,key in ((PO,KEY),(GO,b"z"*32)):
            self.assertEqual(life.retry(self.db,app,key,source,now=DUE,document_reader=Mock())["status"],"held")
            self.assertEqual(life.purge(self.db,app,key,now=NOW+life.RETENTION_SECONDS)["status"],"held")
        self.assertEqual(source.reads,[])
        self.assertEqual(len(self.queue()),1)

    def test_rollback_does_not_create_lifecycle_or_queue_rows(self):
        source=Fake(8,{1:self.raw,2:RuntimeError("fixture")})
        with self.assertRaises(collector.CollectorError):
            self.scan(source)
        for table in ("observation_retention","receipt_retention","mail_review_queue"):
            self.assertEqual(self.db.execute("SELECT count(*) FROM "+table).fetchone()[0],0)

    def test_expired_review_not_read_even_before_purge(self):
        source=Fake(8,{1:self.raw})
        self.scan(source)
        source.reads.clear()
        self.assertEqual(self.retry(source,now=NOW+life.RETENTION_SECONDS)["reviewed"],0)
        self.assertEqual(source.reads,[])
