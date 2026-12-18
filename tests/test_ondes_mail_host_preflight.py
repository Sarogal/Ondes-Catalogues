"""Synthetic host preflight, including real disposable SQLite process tests."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import ondes_mail_host_preflight as host


class HostPreflightTests(unittest.TestCase):
    def test_real_scratch_lock_and_crash_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            result=host.storage_probe(root)
            for name in ("privateScratchRoot","freeSpaceProfile","accountAndKeyBinding",
                         "privateModes","crossProcessLock","lockReleased","crashRollback",
                         "reopenIntegrity","directoryFsync"):
                self.assertTrue(result[name],name)
            self.assertEqual(list(root.iterdir()),[])

    def test_insecure_root_refused_without_creating_data(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            root.chmod(0o755)
            try:
                result=host.storage_probe(root)
                self.assertFalse(any(result.values()))
                self.assertEqual(list(root.iterdir()),[])
            finally:
                root.chmod(0o700)

    def test_indirect_symlink_root_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            real=root/"real"
            real.mkdir(mode=0o700)
            (real/"scratch").mkdir(mode=0o700)
            alias=root/"alias"
            alias.symlink_to(real,target_is_directory=True)
            result=host.storage_probe(alias/"scratch")
            self.assertFalse(any(result.values()))
            self.assertEqual(list((real/"scratch").iterdir()),[])

    def test_native_checks_explicit_only_and_no_readiness_claim(self):
        good={name:True for name in host.BINARIES}
        good.update(systemPillow=True,dkimpyPinned=True,tesseractFrenchEnglish=True,fixtureFont=True)
        with patch.object(host,"dependency_checks",return_value=good), \
             patch.object(host,"storage_probe",return_value={"test":True}), \
             patch.object(host.documents,"run") as documents, \
             patch.object(host.crypto,"run") as crypto, \
             patch.object(host.spreadsheets,"run") as spreadsheets:
            result=host.run("/fixture")
        self.assertEqual(result["status"],"blocked")
        self.assertEqual(result["nativeChecks"],{"documents":None,"dkim":None,"spreadsheets":None})
        self.assertFalse(result["productionReady"])
        documents.assert_not_called()
        crypto.assert_not_called()
        spreadsheets.assert_not_called()

    def test_missing_native_dependency_blocks_native_execution(self):
        bad={name:False for name in host.BINARIES}
        bad.update(systemPillow=False,dkimpyPinned=False,tesseractFrenchEnglish=False,fixtureFont=False)
        with patch.object(host,"dependency_checks",return_value=bad), \
             patch.object(host,"storage_probe",return_value={"test":True}), \
             patch.object(host.documents,"run") as documents, \
             patch.object(host.crypto,"run") as crypto, \
             patch.object(host.spreadsheets,"run") as spreadsheets:
            result=host.run("/fixture",native=True)
        self.assertEqual(result["nativeChecks"],{"documents":False,"dkim":False,"spreadsheets":False})
        self.assertFalse(result["productionReady"])
        documents.assert_not_called()
        crypto.assert_not_called()
        spreadsheets.assert_not_called()

    def test_successful_local_checks_never_grant_production_access(self):
        good={name:True for name in host.BINARIES}
        good.update(systemPillow=True,dkimpyPinned=True,tesseractFrenchEnglish=True,fixtureFont=True)
        with patch.object(host,"dependency_checks",return_value=good), \
             patch.object(host,"storage_probe",return_value={"test":True}), \
             patch.object(host.documents,"run",return_value={"status":"passed"}), \
             patch.object(host.crypto,"run",return_value={"status":"passed"}), \
             patch.object(host.spreadsheets,"run",return_value=self.spreadsheet_report()), \
             patch.object(host.os,"geteuid",return_value=1001):
            result=host.run("/fixture",native=True)
        self.assertEqual(result["status"],"local_checks_passed")
        for flag in ("rebootPersistenceVerified","separateServiceIdentitiesVerified",
                     "backupRestoreVerified","trustedDnsVerified","realMailAuthorized","productionReady"):
            self.assertFalse(result[flag])

    def spreadsheet_report(self):
        # Build a complete synthetic protocol result, not a real sandbox run.
        checks={}
        for app in ("grossesondes","ptitesondes"):
            for kind in ("csv","xlsx","ods","xls"):
                for prefix in ("annual","changes"):
                    checks[prefix+"_"+kind+"_"+app]=dict.fromkeys(
                        ("exact","repeat","wrongApplication","wrongPurpose","malformed"),True)
            for kind in ("xlsx","ods","xls"):
                checks["native_"+kind+"_"+app]={"exact":True,"repeat":True}
        return {"schema":"ondes.mail.spreadsheet.native-preflight.v1",
                "status":"passed","syntheticOnly":True,"hostCompatible":True,
                "isolationProbePassed":True,"productionReady":False,
                "publicationAllowed":False,"productionWrites":0,
                "expectedModes":16,"passedModes":16,"expectedNativeCases":6,
                "passedNativeCases":6,"checks":checks}

    def test_spreadsheet_partial_or_inconsistent_report_blocks_host(self):
        good={name:True for name in host.BINARIES}
        good.update(systemPillow=True,dkimpyPinned=True,tesseractFrenchEnglish=True,fixtureFont=True)
        reference=self.spreadsheet_report()
        variants=[{"status":"passed"}]
        for field,value in (("status","blocked"),("passedModes",15),
                            ("passedNativeCases",5),("isolationProbePassed",False),
                            ("productionReady",True),("productionWrites",False),
                            ("publicationAllowed",True)):
            variants.append({**reference,field:value})
        bad=copy.deepcopy(reference)
        bad["checks"].pop("native_xls_ptitesondes")
        variants.append(bad)
        bad=copy.deepcopy(reference)
        bad["checks"]["annual_csv_grossesondes"]["wrongPurpose"]=False
        variants.append(bad)
        for report in variants:
            with self.subTest(report=report.get("status")), \
                 patch.object(host,"dependency_checks",return_value=good), \
                 patch.object(host,"storage_probe",return_value={"test":True}), \
                 patch.object(host.documents,"run",return_value={"status":"passed"}), \
                 patch.object(host.crypto,"run",return_value={"status":"passed"}), \
                 patch.object(host.spreadsheets,"run",return_value=report), \
                 patch.object(host.os,"geteuid",return_value=1001):
                result=host.run("/fixture",native=True)
                self.assertEqual(result["status"],"blocked")
                self.assertEqual(result["nativeChecks"],
                                 {"documents":True,"dkim":True,"spreadsheets":False})
                self.assertFalse(result["productionReady"])

    def test_root_does_not_launch_spreadsheet_campaign(self):
        good={name:True for name in host.BINARIES}
        good.update(systemPillow=True,dkimpyPinned=True,tesseractFrenchEnglish=True,fixtureFont=True)
        with patch.object(host,"dependency_checks",return_value=good), \
             patch.object(host,"storage_probe",return_value={"test":True}), \
             patch.object(host.documents,"run",return_value={"status":"passed"}), \
             patch.object(host.crypto,"run",return_value={"status":"passed"}), \
             patch.object(host.spreadsheets,"run") as launch, \
             patch.object(host.os,"geteuid",return_value=0):
            result=host.run("/fixture",native=True)
        self.assertEqual(result["status"],"blocked")
        self.assertFalse(result["nativeChecks"]["spreadsheets"])
        launch.assert_not_called()

    def test_overlay_is_not_a_validated_durable_filesystem_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(host,"filesystem",return_value="overlay"):
                result=host.storage_probe(Path(directory))
            self.assertFalse(result["localFilesystemProfile"])
            self.assertTrue(result["crashRollback"])
