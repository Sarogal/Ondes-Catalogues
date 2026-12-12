"""Protocol coverage, without falsely claiming real host isolation."""
import unittest
from unittest.mock import patch

from scripts import ondes_mail_spreadsheet_preflight as preflight
from scripts import ondes_mail_spreadsheet_worker as worker


class SpreadsheetNativePreflightTests(unittest.TestCase):
    def test_fixed_fixtures_cover_all_modes_and_native_profiles(self):
        cases=list(preflight.fixtures())
        self.assertEqual(len(cases),22)
        self.assertEqual({mode for name,mode,_,_,_ in cases
                          if not name.startswith("native_")},worker.MODES)
        self.assertEqual(len({name for name,_,_,_,_ in cases}),22)
        for name,mode,data,claims,proofs in cases:
            with self.subTest(case=name):
                result=worker.research(mode,data)
                self.assertEqual((result["status"],result["claims"],result["fieldProofs"]),
                                 ("review",claims,proofs),result)

    def test_no_launch_or_fixture_read_on_failed_probe(self):
        for host,probe in ((False,True),(True,False),(True,ValueError("private"))):
            with self.subTest(host=host,probe=type(probe).__name__), \
                    patch.object(preflight,"host_ready",return_value=host), \
                    patch.object(preflight.docs,"isolation_probe",
                                 side_effect=probe if isinstance(probe,Exception) else None,
                                 return_value=probe) as gate, \
                    patch.object(preflight,"fixtures") as fixtures, \
                    patch.object(preflight.docs,"sandbox_output") as launch:
                r=preflight.run()
                self.assertEqual(r["status"],"blocked")
                self.assertEqual(r["checks"],{})
                self.assertFalse(r["productionReady"])
                self.assertFalse(r["isolationProbePassed"])
                self.assertNotIn("private",repr(r))
                self.assertEqual(gate.call_count,int(host))
                fixtures.assert_not_called()
                launch.assert_not_called()

    def test_real_launcher_protocol_emulated_and_one_failure_blocks(self):
        # This is explicitly a unit simulation, not an isolation test.
        def emulate(mode,data):
            return worker.encode(worker.research(mode,data))
        with patch.object(preflight,"host_ready",return_value=True), \
                patch.object(preflight.docs,"isolation_probe",return_value=True), \
                patch.object(preflight.docs,"sandbox_output",side_effect=emulate) as launch:
            r=preflight.run()
        self.assertEqual((r["status"],r["passedModes"],r["passedNativeCases"]),
                         ("passed",16,6),r)
        self.assertEqual(launch.call_count,92)
        self.assertFalse(r["productionReady"])
        self.assertFalse(r["publicationAllowed"])
        self.assertEqual(r["productionWrites"],0)
        self.assertNotIn("Fixture Alpha",repr(r))
        calls=[]
        def fail_once(mode,data):
            calls.append(1)
            if len(calls)==1:
                return "invalid response"
            return emulate(mode,data)
        with patch.object(preflight,"host_ready",return_value=True), \
                patch.object(preflight.docs,"isolation_probe",return_value=True), \
                patch.object(preflight.docs,"sandbox_output",side_effect=fail_once):
            r=preflight.run()
        self.assertEqual((r["status"],r["passedModes"],r["passedNativeCases"]),
                         ("blocked",15,6),r)

    def test_failed_worker_launch_never_calls_host_reader(self):
        name,mode,data,claims,proofs=next(iter(preflight.fixtures()))
        with patch.object(preflight.docs,"sandbox_output",side_effect=ValueError), \
                patch.object(worker,"research") as host:
            r=preflight.run_case(mode,data,claims,proofs,extra=True)
        self.assertEqual(set(r),{"exact","repeat","wrongApplication","wrongPurpose","malformed"})
        self.assertFalse(any(r.values()))
        host.assert_not_called()
