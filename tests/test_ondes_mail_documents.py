"""Synthetic-only document tests; no real mail or native parser on the host."""
from pathlib import Path
import tempfile
import io
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock

from scripts import ondes_mail_documents as docs
from scripts import ondes_mail_document_worker as worker
from scripts import ondes_mail_document_preflight as preflight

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
        for flag in ("--unshare-all","--unshare-user","--disable-userns","--die-with-parent","--clearenv","--cap-drop","--remount-ro","--size"):
            self.assertIn(flag,args)
        self.assertNotIn("--share-net",args)
        self.assertEqual(args[args.index("--size")+1],str(docs.TMPFS_BYTES))
        self.assertEqual(args[args.index("--remount-ro")+1],"/")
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
        clean="Pages: 2\nEncrypted: no\nJavaScript: no\nForm: none\n"
        for info in (clean.replace("Pages: 2","Pages: 7"),
                     clean.replace("Encrypted: no","Encrypted: yes"),
                     clean.replace("Pages: 2\n",""),
                     clean+"Pages: 1\n",
                     clean.replace("JavaScript: no","JavaScript: yes"),
                     clean.replace("Form: none","Form: AcroForm"),
                     clean.replace("Form: none\n","")):
            with self.subTest(info=info),patch.object(worker,"command",return_value=info) as cmd:
                with self.assertRaises(ValueError):
                    worker.pdf_text("/tmp/fixture")
                self.assertEqual(cmd.call_count,1)
        with patch.object(worker,"command",side_effect=[
            clean,"0 embedded files\n","Synthetic extracted text"]) as cmd:
            self.assertEqual(worker.pdf_text("/tmp/fixture"),"Synthetic extracted text")
            self.assertEqual(cmd.call_args.args[0],
                 ["/usr/bin/pdftotext","-enc","UTF-8","-f","1",
                  "-l","2",worker.INPUT,"-"])
        with patch.object(worker,"command",side_effect=[clean,"1 embedded files\n"]) as cmd:
            with self.assertRaises(ValueError):
                worker.pdf_text("/tmp/fixture")
            self.assertEqual(cmd.call_count,2)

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


class IsolationRuntimeContractTests(unittest.TestCase):
    def check(self,*,same_namespace=None,interfaces="lo",caps="0000000000000000",
              nnp="1",writable=None,temp_size=worker.TMPFS_BYTES,extra_env=False,extra_path=None):
        parent=",".join(f"{name}:[1]" for name in worker.NAMESPACES)
        env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8","ONDES_PARENT_NAMESPACES":parent}
        if extra_env:
            env["FIXTURE_SECRET"]="not-real"
        def link(path):
            name=path.rsplit("/",1)[1]
            return f"{name}:[{1 if name==same_namespace else 2}]"
        def opened(path,**kwargs):
            if path=="/proc/self/status":
                return io.StringIO(f"CapEff:\t{caps}\nCapPrm:\t0\nCapAmb:\t0\nNoNewPrivs:\t{nnp}\n")
            if path=="/proc/net/dev":
                return io.StringIO("\n".join(f"{name}: 0" for name in interfaces.split(",")))
            raise AssertionError("unexpected path")
        def fs(path):
            return SimpleNamespace(f_flag=0 if path in ("/tmp",writable) else os.ST_RDONLY,
                                   f_frsize=1,f_blocks=temp_size)
        with patch.dict(worker.os.environ,env,clear=True), \
             patch.object(worker.os,"readlink",side_effect=link), \
             patch.object(worker.os,"statvfs",side_effect=fs), \
             patch.object(worker.os.path,"exists",side_effect=lambda p:p==extra_path), \
             patch("builtins.open",side_effect=opened):
            worker.isolation_checks()

    def test_runtime_contract_refuses_missing_isolation(self):
        self.check()
        for change in ({"same_namespace":"net"},{"same_namespace":"user"},
                       {"interfaces":"lo,eth0"},{"caps":"1"},{"nnp":"0"},
                       {"writable":"/work/input"},{"writable":"/"},
                       {"temp_size":worker.TMPFS_BYTES+1},{"extra_env":True},
                       {"extra_path":"/home"}):
            with self.subTest(change=change),self.assertRaises(ValueError):
                self.check(**change)

    def test_worker_does_not_start_native_parser_when_isolation_check_fails(self):
        with patch.object(worker.sys,"argv",["worker","application/pdf"]), \
             patch.object(worker,"limits"), \
             patch.object(worker,"isolation_checks",side_effect=ValueError), \
             patch.object(worker,"pdf_text") as native:
            self.assertEqual(worker.main(),1)
            native.assert_not_called()

    def test_preflight_blocks_before_native_tests_without_real_probe(self):
        with patch.object(docs,"isolation_probe",side_effect=ValueError), \
             patch.object(docs,"analyze") as native:
            result=preflight.run()
            self.assertEqual(result["status"],"blocked")
            self.assertEqual(result["checks"],{"isolation":False})
            self.assertFalse(result["productionReady"])
            native.assert_not_called()

    def test_probe_uses_fixed_worker_and_checks_exact_token(self):
        with patch.object(docs,"sandbox_output",return_value=docs.PROBE_TOKEN) as run:
            self.assertTrue(docs.isolation_probe())
            self.assertEqual(run.call_args.args[0],"--probe")
        with patch.object(docs,"sandbox_output",return_value="unexpected"):
            with self.assertRaises(ValueError):
                docs.isolation_probe()

    def test_pdf_fixtures_are_deterministic_bounded_and_synthetic(self):
        data=preflight.pdf_fixture()
        self.assertEqual(data,preflight.pdf_fixture())
        self.assertTrue(docs.signature_matches("application/pdf",data))
        self.assertNotIn(b"/JavaScript",data)
        self.assertIn(b"/JavaScript",preflight.pdf_fixture(javascript=True))
        self.assertIn(b"/Count 7",preflight.pdf_fixture(7))
        with self.assertRaises(ValueError):
            preflight.pdf_fixture(8)
