"""Synthetic host preflight, including real disposable SQLite process tests."""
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
             patch.object(host.crypto,"run") as crypto:
            result=host.run("/fixture")
        self.assertEqual(result["status"],"blocked")
        self.assertEqual(result["nativeChecks"],{"documents":None,"dkim":None})
        self.assertFalse(result["productionReady"])
        documents.assert_not_called()
        crypto.assert_not_called()

    def test_missing_native_dependency_blocks_native_execution(self):
        bad={name:False for name in host.BINARIES}
        bad.update(systemPillow=False,dkimpyPinned=False,tesseractFrenchEnglish=False,fixtureFont=False)
        with patch.object(host,"dependency_checks",return_value=bad), \
             patch.object(host,"storage_probe",return_value={"test":True}), \
             patch.object(host.documents,"run") as documents, \
             patch.object(host.crypto,"run") as crypto:
            result=host.run("/fixture",native=True)
        self.assertEqual(result["nativeChecks"],{"documents":False,"dkim":False})
        self.assertFalse(result["productionReady"])
        documents.assert_not_called()
        crypto.assert_not_called()

    def test_successful_local_checks_never_grant_production_access(self):
        good={name:True for name in host.BINARIES}
        good.update(systemPillow=True,dkimpyPinned=True,tesseractFrenchEnglish=True,fixtureFont=True)
        with patch.object(host,"dependency_checks",return_value=good), \
             patch.object(host,"storage_probe",return_value={"test":True}), \
             patch.object(host.documents,"run",return_value={"status":"passed"}), \
             patch.object(host.crypto,"run",return_value={"status":"passed"}), \
             patch.object(host.os,"geteuid",return_value=1001):
            result=host.run("/fixture",native=True)
        self.assertEqual(result["status"],"local_checks_passed")
        for flag in ("rebootPersistenceVerified","separateServiceIdentitiesVerified",
                     "backupRestoreVerified","trustedDnsVerified","realMailAuthorized","productionReady"):
            self.assertFalse(result[flag])

    def test_overlay_is_not_a_validated_durable_filesystem_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(host,"filesystem",return_value="overlay"):
                result=host.storage_probe(Path(directory))
            self.assertFalse(result["localFilesystemProfile"])
            self.assertTrue(result["crashRollback"])
