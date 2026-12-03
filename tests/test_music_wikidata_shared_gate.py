"""Offline regression tests for shared service coordination."""
import datetime as dt
import unittest

from scripts import music_wikidata_shared_gate as gate

NOW = int(dt.datetime(2026, 12, 3, 10, tzinfo=dt.timezone.utc).timestamp())


class SharedGateTests(unittest.TestCase):
    def reserve(self, state, lane="batch_qualification", now=NOW, hold=0):
        return gate.reserve(state, lane, now=now, external_hold_until=hold)

    def test_all_lanes_share_one_reservation(self):
        for lane in gate.LANES:
            state, ticket = self.reserve(gate.empty(), lane)
            self.assertEqual(ticket["lane"], lane)
            for other in gate.LANES:
                self.assertIsNone(self.reserve(state, other, NOW+1)[1])
            self.assertEqual(gate.empty()["reservation"], None)

    def test_external_hold_blocks_all_lanes(self):
        for lane in gate.LANES:
            self.assertIsNone(self.reserve(gate.empty(), lane, hold=NOW+1)[1])
        with self.assertRaises(ValueError):
            self.reserve(gate.empty(), hold=None)

    def test_retry_after_applies_to_every_lane(self):
        state, ticket = self.reserve(gate.empty(), "discovery")
        result = gate.finish(state, ticket, now=NOW+10, retry_after=7200)
        self.assertEqual(result["nextAllowedAt"], NOW+7210)
        for lane in gate.LANES:
            self.assertIsNone(self.reserve(result, lane, NOW+7209)[1])
        self.assertIsNotNone(self.reserve(result, now=NOW+7210)[1])

    def test_expired_ticket_never_replayed(self):
        state, ticket = self.reserve(gate.empty())
        self.assertIsNone(self.reserve(state, "discovery", NOW+gate.TTL)[1])
        with self.assertRaises(ValueError):
            gate.finish(state, ticket, now=NOW+gate.TTL)
        result = gate.abandon(state, now=NOW+gate.TTL)
        self.assertIsNone(self.reserve(result, "discovery", NOW+gate.TTL)[1])
        with self.assertRaises(ValueError):
            gate.finish(result, ticket, now=NOW+gate.TTL+1)

    def test_batch_daily_budget_not_reset_by_other_lanes(self):
        state, ticket = self.reserve(gate.empty())
        state = gate.finish(state, ticket, now=NOW+1)
        later = NOW+gate.COOLDOWN+1
        state, ticket = self.reserve(state, "name_research", later)
        state = gate.finish(state, ticket, now=later+1)
        self.assertIsNone(self.reserve(state, now=later+gate.COOLDOWN+1)[1])
        self.assertIsNotNone(self.reserve(state, now=NOW+86400)[1])

    def test_midnight_crossing_keeps_batch_daily_budget(self):
        midnight = int(dt.datetime(2026, 12, 4, tzinfo=dt.timezone.utc).timestamp())
        state, ticket = self.reserve(gate.empty(), now=midnight-60)
        result = gate.finish(state, ticket, now=midnight+10)
        self.assertEqual(result["day"], "2026-12-04")
        self.assertEqual(result["batchOperations"], 1)
        self.assertIsNone(self.reserve(result, now=midnight+gate.COOLDOWN+10)[1])

    def test_invalid_state_or_clock_refused(self):
        state, ticket = self.reserve(gate.empty())
        with self.assertRaises(ValueError):
            self.reserve(state, now=NOW-1)
        with self.assertRaises(ValueError):
            gate.finish(state, dict(ticket, lane="discovery"), now=NOW+1)
        state["eventPublicationAllowed"] = True
        with self.assertRaises(ValueError):
            gate.validate(state)
