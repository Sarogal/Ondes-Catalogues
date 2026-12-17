"""Test bounded reservation transitions and committed private readback."""
import unittest
from unittest.mock import Mock

import music_visual_collection_gate as gate
import music_visual_collection_gate_storage as state_store
import music_visual_collection_preview as preview
import test_music_visual_collection_preview as fixture
from test_music_visual_library_view import DAY
import test_music_visual_asset_storage as gitfixture

NOW=1797420000


class CollectionGateTests(unittest.TestCase):
    def selected(self):
        args = fixture.CollectionPreviewTests().inputs()
        return preview.plan(*args,today=DAY,
                            read_asset=Mock(return_value=None),
                            private_use_authorized=True)["selected"]

    def reserve(self,state,selected=None,now=NOW):
        return gate.reserve(state,selected or self.selected(),now=now,run_id=10,run_attempt=1)

    def test_one_ticket_and_no_replay_after_expiry(self):
        state,ticket=self.reserve(gate.empty())
        self.assertIsNotNone(ticket)
        for now in (NOW,NOW+gate.TTL+1):
            self.assertIsNone(self.reserve(state,now=now)[1])
        with self.assertRaises(ValueError):
            gate.abandon(state,now=NOW+gate.TTL-1)
        recovered=gate.abandon(state,now=NOW+gate.TTL)
        self.assertIsNone(recovered["reservation"])
        self.assertIsNone(self.reserve(recovered,now=NOW+gate.TTL+gate.GLOBAL_INTERVAL)[1])

    def test_finish_same_job_and_retry_after(self):
        state,ticket=self.reserve(gate.empty())
        with self.assertRaises(ValueError):
            gate.finish(state,ticket,now=NOW+1,run_id=11,run_attempt=1,outcome="stored")
        with self.assertRaises(ValueError):
            gate.finish(state,ticket,now=NOW+gate.TTL,run_id=10,run_attempt=1,outcome="stored")
        done=gate.finish(state,ticket,now=NOW+1,run_id=10,run_attempt=1,
                         outcome="held",retry_after=3*86400)
        self.assertGreaterEqual(done["origins"][ticket["origin"]],NOW+1+3*86400)
        self.assertGreaterEqual(done["attempts"][ticket["referenceKey"]],NOW+1+gate.FAIL_RETRY)
        self.assertIsNone(self.reserve(done,now=NOW+gate.HOLD)[1])

    def test_daily_budget_and_route_mismatch(self):
        state=gate.empty()
        state.update(day=gate.clock.day_for(NOW).isoformat(),dailyAttempts=gate.DAILY_LIMIT,
                     lastTransitionAt=NOW)
        self.assertIsNone(self.reserve(state)[1])
        selected=self.selected()
        selected["route"]["origin"]="other.example.org"
        self.assertIsNone(self.reserve(gate.empty(),selected)[1])

    def test_private_storage_preview_commit_and_recovery(self):
        f=gitfixture.VisualAssetStorageTests()
        f.setUp()
        try:
            kw=dict(now=NOW,run_id=10,run_attempt=1,allow_bootstrap=True)
            selected=self.selected()
            ticket=state_store.reserve(f.repo,f.base,selected,**kw)
            self.assertFalse((f.repo/state_store.TARGET).exists())
            self.assertEqual(state_store.reserve(f.repo,f.base,selected,mode="write",**kw),ticket)
            f.commit()
            state,_=state_store.load(f.repo,f.base)
            self.assertEqual(state["reservation"],ticket)
            self.assertIsNone(state_store.reserve(f.repo,f.base,selected,**kw))
            state_store.abandon(f.repo,f.base,now=NOW+gate.TTL)
            f.commit()
            recovered,_=state_store.load(f.repo,f.base)
            self.assertIsNone(recovered["reservation"])
            self.assertGreater(recovered["origins"][ticket["origin"]],NOW+gate.TTL)
        finally:
            f.doCleanups()
