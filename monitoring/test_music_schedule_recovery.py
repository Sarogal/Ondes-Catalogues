import datetime as dt
import unittest
from music_schedule_recovery import decision, run, FLAGS
from test_music_schedule_observation import NOW, run as fixture
from music_schedule_observation import REPO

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
