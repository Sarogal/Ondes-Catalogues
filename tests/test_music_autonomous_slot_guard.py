import copy
import unittest
from scripts import music_autonomous_slot_guard as guard

SLOT = guard.slot_at(1796380000)

class Store:
    def __init__(self):
        self.rev = 1
        self.state = guard.empty()
        self.writes = 0
    def read(self):
        return self.rev, copy.deepcopy(self.state)
    def compare_and_swap(self, rev, state):
        if self.rev != rev:
            raise ValueError("conflict")
        self.rev += 1
        self.writes += 1
        self.state = copy.deepcopy(state)
        return self.rev

class SlotGuardTests(unittest.TestCase):
    def plan(self, state=None, **kw):
        args = dict(created_at=SLOT+60, now=SLOT+120, run_id=10, attempt=1, trigger="schedule")
        args.update(kw)
        return guard.propose(guard.empty() if state is None else state, **args)

    def test_exact_utc_boundaries(self):
        self.assertEqual(guard.slot_at(SLOT-1), SLOT-7200)
        self.assertEqual(guard.slot_at(SLOT), SLOT)
        self.assertEqual(guard.slot_at(SLOT+7199), SLOT)
        self.assertEqual(guard.slot_at(SLOT+7200), SLOT+7200)

    def test_normal_claim_then_delayed_recovery(self):
        state, reason = self.plan()
        self.assertEqual(reason, "claim_prepared")
        self.assertEqual(self.plan(state, created_at=SLOT+2800, now=SLOT+2801,
             run_id=11, trigger="catchup", requested_slot=SLOT)[1], "slot_consumed")

    def test_recovery_then_late_schedule_or_manual(self):
        state, _ = self.plan(created_at=SLOT+2800, now=SLOT+2801,
                             trigger="catchup", requested_slot=SLOT)
        for trigger in ("schedule","manual"):
            self.assertEqual(self.plan(state, created_at=SLOT+3000, now=SLOT+3001,
                                       trigger=trigger, run_id=11)[1], "slot_consumed")

    def test_wrong_early_and_stale(self):
        self.assertEqual(self.plan(trigger="catchup", requested_slot=SLOT)[1],
                         "wrong_or_early_recovery_slot")
        self.assertEqual(self.plan(trigger="catchup", requested_slot=SLOT-7200,
             created_at=SLOT+2800, now=SLOT+2801)[1], "wrong_or_early_recovery_slot")
        self.assertEqual(self.plan(now=SLOT+7200)[1], "stale_slot")
        self.assertEqual(self.plan(now=SLOT)[1], "clock_skew")

    def test_rerun_refused_even_without_previous_claim(self):
        self.assertEqual(self.plan(attempt=2)[1], "rerun_refused")

    def test_cooldown_crosses_slot_boundary(self):
        state, _ = self.plan(created_at=SLOT+7100, now=SLOT+7150)
        self.assertEqual(self.plan(state, created_at=SLOT+7200, now=SLOT+7201,
                                   run_id=11)[1], "claim_cooldown")
        self.assertIsNotNone(self.plan(state, created_at=SLOT+10800,
                                       now=SLOT+10801, run_id=12)[0])

    def test_invalid_state_refused_and_input_unchanged(self):
        old = guard.empty()
        self.plan(old)
        self.assertEqual(old, guard.empty())
        for bad in ({}, {"schema":guard.SCHEMA,"lastClaim":{}}, True):
            with self.assertRaises(ValueError):
                self.plan(bad)
        with self.assertRaises(ValueError):
            self.plan(run_id=True)

    def acquire(self, store, clock=None, **kw):
        args = dict(clock=clock or (lambda:SLOT+120), created_at=SLOT+60,
                    run_id=10, attempt=1, trigger="schedule")
        args.update(kw)
        return guard.acquire(store, **args)

    def test_durable_claim_then_crash_no_replay(self):
        store = Store()
        self.assertEqual(self.acquire(store), (True,"claim_confirmed"))
        self.assertEqual(self.acquire(store), (False,"slot_consumed"))
        self.assertEqual(store.writes, 1)

    def test_conflict_never_retried(self):
        store = Store()
        def conflict(rev,state):
            store.writes += 1
            raise ValueError("conflict")
        store.compare_and_swap = conflict
        with self.assertRaises(ValueError):
            self.acquire(store)
        self.assertEqual(store.writes, 1)

    def test_failed_readback_does_not_restore_claim(self):
        store = Store()
        real_read = store.read
        def read():
            if store.writes:
                raise ValueError("readback unavailable")
            return real_read()
        store.read = read
        with self.assertRaises(ValueError):
            self.acquire(store)
        store.read = real_read
        self.assertEqual(self.acquire(store), (False,"slot_consumed"))

    def test_boundary_after_commit_consumes_without_authorizing(self):
        store = Store()
        moments = iter([SLOT+120,SLOT+7200])
        self.assertEqual(self.acquire(store,clock=lambda:next(moments)),
                         (False,"claim_expired_after_commit"))
        self.assertEqual(store.writes,1)

if __name__ == "__main__":
    unittest.main()
