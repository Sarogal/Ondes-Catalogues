import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from music_schedule_recovery import decision, run, FLAGS
from test_music_schedule_observation import NOW, run as fixture
from music_schedule_observation import REPO, INTAKE_SOURCE, FESTIVAL_PUBLISHER_SOURCE

class MusicRecoveryTests(unittest.TestCase):
    def env(self, **kw):
        return dict({"GITHUB_REPOSITORY":REPO,"GITHUB_REF":"refs/heads/main",
                     "GITHUB_EVENT_NAME":"schedule","GH_TOKEN":"fixture",**FLAGS},**kw)

    def test_exact_slot_and_grace(self):
        payload,reason=decision([],NOW)
        self.assertEqual(reason,"missing_slot")
        expected=int(dt.datetime(2026,12,4,8,49,tzinfo=dt.timezone.utc).timestamp())
        self.assertEqual(payload,{"ref":"main","inputs":{"confirmation":"execute-catchup-slot",
                                                           "recovery_slot":str(expected)}})
        self.assertIsNone(decision([],NOW-dt.timedelta(minutes=10))[0])
        self.assertEqual(decision([],NOW+dt.timedelta(minutes=60)),(None,"too_late"))

    def test_active_recent_and_scheduled_refused(self):
        for rows in ([fixture(1000,status="queued")],[fixture(5)],
                     [fixture(5,event="workflow_dispatch")],[fixture(-10)]):
            self.assertIsNone(decision(rows,NOW)[0])

    def test_all_flags_required_without_api(self):
        for flag in FLAGS:
            self.assertEqual(run(self.env(**{flag:"disabled"}),
                                 request_api=lambda *_:self.fail("API"),
                                 clock=lambda:NOW),"disabled")

    def test_untrusted_event_refused(self):
        for env in (self.env(GITHUB_REF="refs/heads/dev"),
                    self.env(GITHUB_EVENT_NAME="pull_request"),
                    self.env(GITHUB_REPOSITORY="other/repo")):
            with self.assertRaises(ValueError):
                run(env, request_api=lambda *_:self.fail("API"),clock=lambda:NOW)

    def test_fresh_check_before_single_dispatch(self):
        calls=[]
        def api(token,body=None):
            calls.append(body)
            return []
        self.assertEqual(run(self.env(),request_api=api,clock=lambda:NOW),
                         "protected_dispatch_requested")
        self.assertEqual(calls,[None,None,decision([],NOW)[0]])

    def test_intake_success_wakeup_respects_exact_same_slot_guards(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"event.json"
            path.write_text(json.dumps({"repository":{"full_name":REPO},
                "workflow_run":{"name":INTAKE_SOURCE,"head_repository":{"full_name":REPO},
                    "head_branch":"main","event":"push","status":"completed",
                    "conclusion":"success"}}),encoding="utf-8")
            env=self.env(GITHUB_EVENT_NAME="workflow_run",GITHUB_EVENT_PATH=str(path))
            calls=[]
            def api(token,body=None):
                calls.append(body)
                return []
            self.assertEqual(run(env,request_api=api,clock=lambda:NOW),"protected_dispatch_requested")
            self.assertEqual(calls,[None,None,decision([],NOW)[0]])
            calls.clear()
            self.assertEqual(run(env,request_api=api,clock=lambda:NOW-dt.timedelta(minutes=10)),
                             "within_grace")
            self.assertEqual(calls,[None])
            calls.clear()
            self.assertEqual(run(env,request_api=api,clock=lambda:NOW+dt.timedelta(minutes=60)),
                             "too_late")
            self.assertEqual(calls,[None])
            self.assertEqual(run(env,request_api=lambda token:[fixture(2,status="in_progress")],
                                 clock=lambda:NOW),"active_cycle")
            self.assertEqual(run(env,request_api=lambda token:[fixture(2,event="workflow_dispatch")],
                                 clock=lambda:NOW),"recent_cycle")

    def test_festival_publisher_push_wakeup_cannot_bypass_slot_guards(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"event.json"
            row={"name":FESTIVAL_PUBLISHER_SOURCE,
                 "head_repository":{"full_name":REPO},
                 "head_branch":"main","event":"push",
                 "status":"completed","conclusion":"success"}
            def event():
                path.write_text(json.dumps({"repository":{"full_name":REPO},
                                "workflow_run":row}),encoding="utf-8")
            event()
            env=self.env(GITHUB_EVENT_NAME="workflow_run",GITHUB_EVENT_PATH=str(path))
            calls=[]
            def api(token,body=None):
                calls.append(body)
                return []
            self.assertEqual(run(env,request_api=api,clock=lambda:NOW),"protected_dispatch_requested")
            self.assertEqual(calls,[None,None,decision([],NOW)[0]])
            calls.clear()
            self.assertEqual(run(env,request_api=api,clock=lambda:NOW-dt.timedelta(minutes=10)),
                             "within_grace")
            self.assertEqual(calls,[None])
            self.assertEqual(run(env,request_api=lambda token:[fixture(2,status="pending")],
                                 clock=lambda:NOW),"active_cycle")
            self.assertEqual(run(env,request_api=lambda token:[fixture(2,event="workflow_dispatch")],
                                 clock=lambda:NOW),"recent_cycle")
            row["event"]="workflow_dispatch"
            event()
            with self.assertRaises(ValueError):
                run(env,request_api=lambda *_:self.fail("API"),clock=lambda:NOW)

    def test_late_schedule_or_slot_change_prevents_dispatch(self):
        for histories,clocks in (([[],[fixture(1)]],[NOW,NOW]),
                                  ([[],[]],[NOW,NOW+dt.timedelta(hours=2)])):
            items=iter(histories)
            moments=iter(clocks)
            def api(token,body=None):
                self.assertIsNone(body)
                return next(items)
            self.assertEqual(run(self.env(),request_api=api,clock=lambda:next(moments)),
                             "changed_before_dispatch")

    def test_ambiguous_dispatch_not_retried(self):
        calls=[]
        def api(token,body=None):
            calls.append(body)
            if body is not None:
                raise ValueError("timeout")
            return []
        with self.assertRaises(ValueError):
            run(self.env(),request_api=api,clock=lambda:NOW)
        self.assertEqual(len(calls),3)

if __name__ == "__main__":
    unittest.main()
