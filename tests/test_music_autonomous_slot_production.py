import copy
import datetime as dt
import unittest
from unittest.mock import patch
from scripts import music_autonomous_slot_production as prod
from scripts import music_autonomous_slot_guard as guard

SLOT = guard.slot_at(1796380000)
STAMP = dt.datetime.fromtimestamp(SLOT+60, dt.timezone.utc).isoformat()
META = {"id":10, "run_attempt":1, "event":"schedule", "status":"in_progress",
        "repository":{"full_name":prod.REPO}, "head_repository":{"full_name":prod.REPO},
        "head_branch":"main", "path":prod.WORKFLOW, "created_at":STAMP}

class SlotProductionTests(unittest.TestCase):
    def identity(self, meta=None, **kw):
        args = dict(run_id=10, attempt=1, event="schedule")
        args.update(kw)
        return prod.run_identity(copy.deepcopy(META) if meta is None else meta, **args)

    def test_api_run_identity(self):
        self.assertEqual(self.identity(),dict(created_at=SLOT+60, run_id=10,
                                             attempt=1, trigger="schedule"))
        meta = dict(META, event="workflow_dispatch")
        self.assertEqual(self.identity(meta,event="workflow_dispatch")["trigger"],"manual")

    def test_untrusted_metadata_rejected(self):
        for changed in ({"id":11},{"id":True},{"run_attempt":2},{"head_branch":"dev"},
                        {"event":"pull_request"},{"path":"other.yml"},{"status":"completed"},
                        {"repository":{"full_name":"other/repo"}},
                        {"head_repository":{"full_name":"other/repo"}},
                        {"created_at":"2026-12-04T10:00:00"}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                self.identity(dict(META,**changed))

    def test_guard_acquisition_bound_to_metadata(self):
        with patch.object(prod.storage,"Store") as store, patch.object(guard,"acquire",return_value=(True,"claim_confirmed")) as acquire:
            store.return_value.base = "new"
            clock = lambda:SLOT+120
            self.assertEqual(prod.acquire("repo","base",metadata=META,run_id=10,
                                          attempt=1,event="schedule",clock=clock),
                             {"allowed":True,"reason":"claim_confirmed","base":"new"})
            acquire.assert_called_once_with(store.return_value, clock=clock, **self.identity())

    def test_catchup_identity_exact_slot_and_grace(self):
        args = dict(event="workflow_dispatch", confirmation="execute-catchup-slot", recovery_slot=str(SLOT))
        meta=dict(META,event="workflow_dispatch",created_at=dt.datetime.fromtimestamp(SLOT+2800,dt.timezone.utc).isoformat())
        identity=self.identity(meta,**args)
        self.assertEqual(identity["trigger"],"catchup")
        self.assertEqual(identity["requested_slot"],SLOT)
        state, reason=guard.propose(guard.empty(),now=SLOT+2801,**identity)
        self.assertEqual(reason,"claim_prepared")
        self.assertEqual(state["lastClaim"]["slot"],SLOT)
        for value in (None,"",str(SLOT+1),"0"+str(SLOT),"NaN"):
            with self.assertRaises(ValueError):
                self.identity(meta,**dict(args,recovery_slot=value))
        self.assertEqual(guard.propose(guard.empty(),now=SLOT+2801,**dict(identity,requested_slot=SLOT-7200))[1],"wrong_or_early_recovery_slot")

    def test_catchup_receipt_cannot_be_used_as_manual_or_other_slot(self):
        state,_=guard.propose(guard.empty(),created_at=SLOT+2800,now=SLOT+2801,
                              run_id=10,attempt=1,trigger="catchup",requested_slot=SLOT)
        with patch.object(prod.storage,"Store") as store:
            store.return_value.read.return_value=("base",state)
            args=dict(run_id=10,attempt=1,event="workflow_dispatch",clock=lambda:SLOT+2802,
                      confirmation="execute-catchup-slot",recovery_slot=str(SLOT))
            prod.verify_current("repo","base",**args)
            for change in (dict(recovery_slot=str(SLOT+7200)),
                           dict(confirmation="execute-one-cycle",recovery_slot=None)):
                with self.assertRaises(ValueError):
                    prod.verify_current("repo","base",**dict(args,**change))

    def test_receipt_must_be_current(self):
        state,_ = guard.propose(guard.empty(),created_at=SLOT+60,now=SLOT+120,
                                 run_id=10,attempt=1,trigger="schedule")
        with patch.object(prod.storage,"Store") as store:
            store.return_value.read.return_value = ("base",state)
            prod.verify_current("repo","base",run_id=10,attempt=1,event="schedule",clock=lambda:SLOT+121)
            for args in (dict(run_id=11),dict(attempt=2),dict(event="workflow_dispatch"),
                         dict(clock=lambda:SLOT+7200),dict(clock=lambda:SLOT+1)):
                kw = dict(run_id=10,attempt=1,event="schedule",clock=lambda:SLOT+121)
                kw.update(args)
                with self.assertRaises(ValueError):
                    prod.verify_current("repo","base",**kw)
            store.return_value.read.return_value = ("other",state)
            with self.assertRaises(ValueError):
                prod.verify_current("repo","base",run_id=10,attempt=1,event="schedule",clock=lambda:SLOT+121)

if __name__ == "__main__":
    unittest.main()
