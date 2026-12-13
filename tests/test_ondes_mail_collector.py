"""Offline IMAP, isolation and durable checkpoint regressions."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from scripts import ondes_mail_collector as mail

GO="grossesondes"
PO="ptitesondes"
KEY=b"k"*32
OTHER=b"z"*32
RAW=(b"From: Organisateur <press@example.org>\r\n"
     b"Subject: Concert metal\r\n"
     b"Authentication-Results: forged.example; dkim=pass\r\n"
     b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
     b"Concert metal 10/04/2027 https://example.org/private-token\r\n")
CHILD=(b"From: Bibliotheque <info@example.org>\r\nSubject: Atelier enfants\r\n"
       b"Content-Type: text/plain\r\n\r\nAtelier enfants 2027-04-11\r\n")


class Fake:
    def __init__(self, epoch, messages, *, next_uid=None):
        self.uidvalidity=epoch
        self.uidnext=next_uid if next_uid is not None else max(messages,default=0)+1
        self.messages=messages
        self.reads=[]
        self.ranges=[]

    def uids(self,first,last):
        self.ranges.append((first,last))
        return sorted(u for u in self.messages if first<=u<=last)

    def read(self,uid):
        self.reads.append(uid)
        raw=self.messages[uid]
        if isinstance(raw,Exception):
            raise raw
        return raw


class MailStateTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path=Path(self.folder.name)/"mail.sqlite"
        self.db=mail.open_state(self.path,GO,KEY)
        self.addCleanup(self.db.close)

    def run_cycle(self,source,bootstrap="history"):
        return mail.collect(source,self.db,GO,KEY,bootstrap=bootstrap)

    def cursor(self):
        return int(self.db.execute("SELECT value FROM meta WHERE name='cursor'").fetchone()[0])

    def test_incremental_reopen_and_exact_duplicate(self):
        first=Fake(8,{1:RAW,3:RAW})
        result=self.run_cycle(first)
        self.assertEqual(result["discoveryHints"],1)
        self.assertEqual(result["duplicates"],1)
        self.assertEqual(self.cursor(),3)
        db=mail.open_state(self.path,GO,KEY)
        try:
            next_source=Fake(8,{1:RAW,3:RAW,6:CHILD})
            result=mail.collect(next_source,db,GO,KEY,bootstrap="history")
            self.assertEqual(next_source.reads,[6])
            self.assertEqual(result["unclassified"],1)
        finally:
            db.close()
        self.assertEqual(self.cursor(),6)
        saved=str(self.db.execute("SELECT * FROM observations").fetchall())
        for secret in ("press@example.org","private-token","Concert metal","forged.example"):
            self.assertNotIn(secret,saved)

    def test_uidvalidity_change_rescan_and_dedupe(self):
        self.run_cycle(Fake(8,{1:RAW}))
        result=self.run_cycle(Fake(9,{1:RAW,2:CHILD}))
        self.assertTrue(result["uidValidityChanged"])
        self.assertEqual(result["duplicates"],1)
        self.assertEqual(result["scanned"],2)
        with self.assertRaises(mail.CollectorError):
            self.run_cycle(Fake(8,{1:RAW,2:CHILD}))
        self.assertEqual(self.cursor(),2)

    def test_first_bootstrap_new_only_and_epoch_reset(self):
        old=Fake(8,{1:RAW,2:CHILD})
        self.assertEqual(self.run_cycle(old,"new_only")["scanned"],0)
        self.assertEqual(self.cursor(),2)
        self.assertEqual(old.reads,[])
        current=Fake(9,{1:RAW})
        self.assertEqual(self.run_cycle(current,"new_only")["scanned"],1)
        with self.assertRaises(mail.CollectorError):
            self.run_cycle(old,"new_only")

    def test_failure_rolls_back_whole_batch_then_resumes(self):
        with self.assertRaisesRegex(mail.CollectorError,"collection_held_no_checkpoint_advance"):
            self.run_cycle(Fake(8,{1:RAW,2:RuntimeError("secret message")}))
        self.assertEqual(self.cursor(),0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM observations").fetchone()[0],0)
        self.assertEqual(self.run_cycle(Fake(8,{1:RAW,2:RAW}))["duplicates"],1)
        self.assertEqual(self.cursor(),2)

    def test_bounds_and_oversized_receipt(self):
        source=Fake(8,{i:None for i in range(1,100)},next_uid=10000)
        result=self.run_cycle(source)
        self.assertEqual(result["scanned"],mail.MAX_MESSAGES)
        self.assertEqual(result["oversizedHeld"],mail.MAX_MESSAGES)
        self.assertEqual(source.ranges,[(1,mail.MAX_UID_SPAN)])
        self.assertEqual(self.cursor(),mail.MAX_MESSAGES)
        self.assertEqual(self.db.execute("SELECT count(*) FROM receipts WHERE status='oversized_held'").fetchone()[0],mail.MAX_MESSAGES)

    def test_app_key_binding_and_editorial_isolation(self):
        for app,key in ((PO,KEY),(GO,OTHER)):
            with self.assertRaises(mail.CollectorError):
                mail.open_state(self.path,app,key)
            with self.assertRaises(mail.CollectorError):
                mail.collect(Fake(8,{1:RAW}),self.db,app,key,bootstrap="history")
        go=mail.inspect(RAW,GO,KEY)
        po=mail.inspect(RAW,PO,OTHER)
        self.assertEqual(go["classification"],"discovery_hint")
        self.assertEqual(go["dates"],["2027-04-10"])
        self.assertEqual(po["classification"],"unclassified")
        self.assertNotEqual(go["senderFingerprint"],po["senderFingerprint"])
        self.assertEqual(mail.inspect(CHILD,PO,OTHER)["classification"],"discovery_hint")
        self.assertFalse(go["senderAuthenticated"])
        self.assertFalse(go["publicationAllowed"])

    def test_attachment_not_executed_or_decoded(self):
        raw=(b"From: sender@example.org\r\nSubject: brochure\r\n"
             b"MIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary=X\r\n\r\n"
             b"--X\r\nContent-Type: text/plain\r\n\r\nBonjour\r\n"
             b"--X\r\nContent-Type: application/pdf\r\n"
             b"Content-Disposition: attachment; filename=brochure.pdf\r\n"
             b"Content-Transfer-Encoding: base64\r\n\r\n!!!!\r\n--X--\r\n")
        hint=mail.inspect(raw,GO,KEY)
        self.assertEqual(hint["classification"],"attachment_review")
        self.assertTrue(hint["hasAttachments"])
        self.assertFalse(hint["publicationAllowed"])


class MailTransportTests(unittest.TestCase):
    def test_tls_readonly_uid_and_peek(self):
        conn=Mock()
        conn.login.return_value=("OK",[])
        conn.select.return_value=("OK",[b"1"])
        conn.response.side_effect=[("UIDVALIDITY",[b"8"]),("UIDNEXT",[b"2"])]
        conn.uid.side_effect=[
            ("OK",[b"1"]),
            ("OK",[f"1 (UID 1 RFC822.SIZE {len(RAW)})".encode()]),
            ("OK",[(f"1 (UID 1 BODY[]<0> {{{len(RAW)}}}".encode(),RAW),b")"]),
        ]
        with patch.object(mail.imaplib,"IMAP4_SSL",return_value=conn) as create:
            source=mail.ImapSource(GO,"fixture")
            self.assertEqual(source.uids(1,1),[1])
            self.assertEqual(source.read(1),RAW)
            source.close()
        self.assertEqual(create.call_args.args,(mail.HOST,993))
        self.assertTrue(create.call_args.kwargs["ssl_context"].check_hostname)
        conn.select.assert_called_once_with("INBOX",readonly=True)
        self.assertIn("BODY.PEEK",conn.uid.call_args.args[-1])
        conn.store.assert_not_called()
        conn.expunge.assert_not_called()
        conn.logout.assert_called_once()

    def test_oversized_never_downloaded_and_wrong_uid_held(self):
        conn=Mock()
        source=mail.ImapSource.__new__(mail.ImapSource)
        source.conn=conn
        conn.uid.return_value=("OK",[f"1 (UID 1 RFC822.SIZE {mail.MAX_BYTES+1})".encode()])
        self.assertIsNone(source.read(1))
        self.assertEqual(conn.uid.call_count,1)
        conn.uid.return_value=("OK",[b"1 (UID 9 RFC822.SIZE 12)"])
        with self.assertRaises(mail.CollectorError):
            source.read(1)


class MailCycleLockTests(unittest.TestCase):
    def test_busy_cycle_does_not_connect_and_other_mailbox_can_run(self):
        with tempfile.TemporaryDirectory() as folder:
            go=Path(folder)/"go.sqlite"
            po=Path(folder)/"po.sqlite"
            fake=Fake(8,{1:CHILD})
            fake.close=Mock()
            with mail.cycle_lock(go), patch.object(mail,"ImapSource",return_value=fake) as source:
                with self.assertRaisesRegex(mail.CollectorError,"^mail_cycle_busy$"):
                    mail.run(GO,"fixture",KEY,go,bootstrap="history")
                source.assert_not_called()
                report=mail.run(PO,"fixture",OTHER,po,bootstrap="history")
                source.assert_called_once_with(PO,"fixture")
                self.assertEqual(report["discoveryHints"],1)
                self.assertFalse(go.exists())
            with mail.cycle_lock(go):
                self.assertTrue(go.with_name("go.sqlite.lock").exists())

    def test_lock_released_after_exception(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"mail.sqlite"
            with self.assertRaises(RuntimeError):
                with mail.cycle_lock(path):
                    raise RuntimeError("fixture")
            with mail.cycle_lock(path):
                pass

    def test_symlink_lock_refused_before_imap(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"mail.sqlite"
            target=Path(folder)/"target"
            target.write_bytes(b"untouched")
            path.with_name("mail.sqlite.lock").symlink_to(target)
            with patch.object(mail,"ImapSource") as source:
                with self.assertRaisesRegex(mail.CollectorError,"^mail_cycle_held$"):
                    mail.run(GO,"fixture",KEY,path,bootstrap="history")
                source.assert_not_called()
            self.assertEqual(target.read_bytes(),b"untouched")

    def test_connection_failure_releases_lock_and_hides_exception(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"mail.sqlite"
            with patch.object(mail,"ImapSource",side_effect=RuntimeError("secret fixture")):
                with self.assertRaisesRegex(mail.CollectorError,"^mail_cycle_held$"):
                    mail.run(GO,"fixture",KEY,path,bootstrap="history")
            with mail.cycle_lock(path):
                pass
