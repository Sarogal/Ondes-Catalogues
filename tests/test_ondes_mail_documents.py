"""Synthetic-only document tests; no real mail or native parser on the host."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from scripts import ondes_mail_documents as docs
from scripts import ondes_mail_document_worker as worker

GO="grossesondes"
PO="ptitesondes"
PDF=b"%PDF-1.7\nsynthetic-only"
PNG=b"\x89PNG\r\n\x1a\nsynthetic-only"
JPEG=b"\xff\xd8\xffsynthetic-only"
WEBP=b"RIFF"+(8).to_bytes(4,"little")+b"WEBPtest"


class DocumentGateTests(unittest.TestCase):
    def test_signature_and_size_checks_before_native_parser(self):
        for mime,data in (("application/pdf",PDF),("image/png",PNG),
                          ("image/jpeg",JPEG),("image/webp",WEBP)):
            with self.subTest(mime=mime):
                self.assertTrue(docs.signature_matches(mime,data))
        for mime,data in (("application/pdf",PNG),("image/png",PDF),
                          ("image/webp",WEBP+b"x"),("application/pdf",b"MZ"),
                          ("application/pdf",PDF+b"x"*docs.MAX_BYTES),
                          ("application/zip",b"PK")):
            reader=Mock()
            result=docs.analyze(mime,data,GO,reader=reader)
            self.assertEqual(result["classification"],"quarantined")
            reader.assert_not_called()

    def test_only_minimal_unpaired_hints_no_public_permission(self):
        result=docs.analyze("application/pdf",PDF,GO,reader=lambda *_:
                            "Concert métal 1er mai 2027 à 20h, https://example.invalid/private-token")
        self.assertEqual(result["classification"],"attachment_review")
        self.assertEqual(result["dates"],["2027-05-01"])
        self.assertEqual(result["times"],["20:00"])
        self.assertTrue(result["documentAnalyzed"])
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["senderAuthenticated"])
        self.assertFalse(result["publicUseVerified"])
        self.assertNotIn("private-token",repr(result))
        result=docs.analyze("application/pdf",PDF,PO,reader=lambda *_:"Concert métal 2027-05-01")
        self.assertEqual(result["dates"],[])

    def test_embargo_child_privacy_and_change_never_return_dates(self):
        for text,reason in (
            ("Concert métal 2027-05-01 sous embargo","restricted_notice"),
            ("Atelier enfants 2027-05-01 date de naissance 2020-05-01","child_privacy_risk"),
            ("Concert annulé 2027-05-01","event_change_unverified"),
        ):
            with self.subTest(reason=reason):
                result=docs.analyze("image/png",PNG,PO,reader=lambda *_:text)
                self.assertEqual(result["classification"],"quarantined")
                self.assertEqual(result["quarantineReason"],reason)
                self.assertEqual(result["dates"],[])
                self.assertEqual(result["times"],[])

    def test_parser_error_not_disclosed_and_empty_text_held(self):
        reader=Mock(side_effect=RuntimeError("private message or secret"))
        result=docs.analyze("application/pdf",PDF,GO,reader=reader)
        self.assertEqual(result["quarantineReason"],"document_worker_held")
        self.assertNotIn("private message",repr(result))
        for text in (""," "*10,"x"*(docs.MAX_OUTPUT+1)):
            self.assertEqual(docs.analyze("application/pdf",PDF,GO,
                reader=lambda *_:text)["quarantineReason"],"document_text_unavailable")


class SandboxContractTests(unittest.TestCase):
    def test_command_is_fixed_and_no_network_or_home_mount(self):
        args=docs.sandbox_command(Path("/tmp/fixture/input"),"application/pdf")
        for flag in ("--unshare-all","--die-with-parent","--clearenv","--cap-drop"):
            self.assertIn(flag,args)
        self.assertNotIn("--share-net",args)
        self.assertNotIn("/home",args)
        self.assertNotIn(str(docs.ROOT),args)
        self.assertEqual(args[-4:],["/usr/bin/python3","-I",
                                    "/work/code/ondes_mail_document_worker.py","application/pdf"])

    def test_sandbox_unavailable_has_no_host_fallback(self):
        with patch.object(docs.Path,"is_file",return_value=False), \
             patch.object(docs.subprocess,"run") as run:
            with self.assertRaisesRegex(ValueError,"sandbox_unavailable"):
                docs.isolated_text("application/pdf",PDF)
            run.assert_not_called()

    def test_sandbox_failed_no_retry_or_host_fallback(self):
        with patch.object(docs.Path,"is_file",return_value=True), \
             patch.object(docs.subprocess,"run",return_value=Mock(returncode=1)) as run:
            with self.assertRaisesRegex(ValueError,"document_worker_held"):
                docs.isolated_text("application/pdf",PDF)
            self.assertEqual(run.call_count,1)
            self.assertEqual(run.call_args.args[0][0],"/usr/bin/bwrap")
            self.assertFalse(run.call_args.kwargs["shell"])
            self.assertEqual(run.call_args.kwargs["env"],{"PATH":"/usr/bin:/bin"})


class WorkerContractTests(unittest.TestCase):
    def test_pdf_page_and_encryption_checks_before_extraction(self):
        for info in ("Pages: 7\nEncrypted: no\n","Pages: 1\nEncrypted: yes\n",
                     "Encrypted: no\n","Pages: 1\nPages: 2\nEncrypted: no\n"):
            with self.subTest(info=info),patch.object(worker,"command",return_value=info) as cmd:
                with self.assertRaises(ValueError):
                    worker.pdf_text("/tmp/fixture")
                self.assertEqual(cmd.call_count,1)
        with patch.object(worker,"command",side_effect=[
            "Pages: 2\nEncrypted: no\n","Synthetic extracted text"]) as cmd:
            self.assertEqual(worker.pdf_text("/tmp/fixture"),"Synthetic extracted text")
            self.assertEqual(cmd.call_args.args[0],
                 ["/usr/bin/pdftotext","-enc","UTF-8","-f","1","-l","2",worker.INPUT,"-"])

    def test_native_commands_use_fixed_env_and_no_shell(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(worker.subprocess,"run") as run:
                def fake(*args,**kwargs):
                    kwargs["stdout"].write(b"fixture")
                run.side_effect=fake
                self.assertEqual(worker.command(["/usr/bin/pdfinfo",worker.INPUT],
                                                directory,"out",5),"fixture")
                self.assertFalse(run.call_args.kwargs["shell"])
                self.assertEqual(run.call_args.kwargs["timeout"],5)
                self.assertEqual(set(run.call_args.kwargs["env"]),
                                 {"PATH","LANG","OMP_THREAD_LIMIT"})
