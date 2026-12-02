"""Offline tests for reservation, throttling and durable admission."""
import copy
import unittest

from scripts import music_international_admission_scheduler as scheduler
from scripts import music_international_admission_client as client
from scripts import music_international_admission_registry as registry
from scripts.concerts_cloud_sync import generic_publisher_genre_attested
from test_music_international_admission_contract import WD, MB, Q, M

NOW = 1796198400
Q2 = "Q98765"
M2 = "12345678-1234-4234-8234-123456789abd"
HINT = {"wikidataId": Q, "musicbrainzId": M, "blockedDates": 10}
OTHER = {"wikidataId": Q2, "musicbrainzId": M2, "blockedDates": 1}


class Transport:
    def __init__(self, failure=None):
        self.failure = failure
        self.calls = []

    def fetch_pair(self, q, m):
        self.calls.append((q, m))
        if self.failure:
            raise self.failure
        return copy.deepcopy((WD, MB))


def reserve(state, hints=None, now=NOW):
    return scheduler.reserve(state, [HINT, OTHER] if hints is None else hints, now=now)


def complete(state, ticket, transport, now=NOW):
    return scheduler.complete(state, ticket, now=now,
                              genre_attested=generic_publisher_genre_attested,
                              transport=transport)


class SchedulerTests(unittest.TestCase):
    def test_priority_and_durable_admission_skips_future_requests(self):
        state, ticket = reserve(scheduler.empty())
        self.assertEqual(ticket["key"], scheduler.pair_key(Q, M))
        self.assertEqual(state["dailyAttempts"], 1)
        transport = Transport()
        result = complete(state, ticket, transport)
        self.assertEqual(transport.calls, [(Q, M)])
        self.assertEqual(result["admissions"]["artists"][Q]["status"], "accepted")
        _, next_ticket = reserve(result, now=NOW + 120)
        self.assertEqual(next_ticket["key"], scheduler.pair_key(Q2, M2))
        _, later = reserve(result, [HINT], now=NOW + 365 * 86400)
        self.assertIsNone(later)
        with self.assertRaises(ValueError):
            complete(result, ticket, transport)

    def test_hold_applies_to_entire_cycle_and_preserves_retry_after(self):
        state, ticket = reserve(scheduler.empty())
        result = complete(state, ticket, Transport(client.ServiceHeld("wikidata", "http_429", 7200)))
        self.assertEqual(result["nextAllowedAt"], NOW + 7200)
        self.assertEqual(result["attempts"][ticket["key"]]["diagnostic"],
                         {"source": "wikidata", "reason": "http_429"})
        self.assertIsNone(reserve(result, now=NOW + 7199)[1])
        self.assertIsNotNone(reserve(result, now=NOW + 7200)[1])

    def test_legacy_holds_remain_valid_and_untrusted_diagnostic_is_redacted(self):
        state, ticket = reserve(scheduler.empty())
        result = complete(state, ticket, Transport(client.ServiceHeld(
            "untrusted source", "secret-looking diagnostic", 3600)))
        self.assertEqual(result["attempts"][ticket["key"]]["diagnostic"],
                         {"source": "unknown", "reason": "unknown"})
        legacy = copy.deepcopy(result)
        del legacy["attempts"][ticket["key"]]["diagnostic"]
        scheduler.validate(legacy)
        self.assertIsNone(reserve(legacy, now=NOW + 3599)[1])
        result["attempts"][ticket["key"]]["diagnostic"]["reason"] = "arbitrary data"
        with self.assertRaises(ValueError):
            scheduler.validate(result)

    def test_unconfirmed_proof_does_not_admit_and_rotates(self):
        state, ticket = reserve(scheduler.empty())
        result = complete(state, ticket, Transport(ValueError("unconfirmed")))
        self.assertEqual(result["admissions"]["artists"], {})
        self.assertEqual(result["attempts"][ticket["key"]]["retryAt"],
                         NOW + scheduler.REVIEW_COOLDOWN)
        self.assertEqual(reserve(result, now=NOW + 120)[1]["key"],
                         scheduler.pair_key(Q2, M2))

    def test_crash_recovery_and_reservation_guard(self):
        state, ticket = reserve(scheduler.empty())
        self.assertIsNone(reserve(state, now=NOW + 120)[1])
        with self.assertRaises(ValueError):
            scheduler.abandon(state, now=NOW + 120)
        result = scheduler.abandon(state, now=NOW + 3600)
        self.assertIsNone(result["reservation"])
        self.assertEqual(result["nextAllowedAt"], NOW + 7200)
        self.assertEqual(result["attempts"][ticket["key"]]["diagnostic"],
                         {"source": "scheduler", "reason": "interrupted_reservation"})

    def test_daily_budget_and_conflicting_hints(self):
        state = scheduler.empty()
        state.update(day=scheduler.day_for(NOW).isoformat(),
                     dailyAttempts=scheduler.DAILY_LIMIT)
        self.assertIsNone(reserve(state)[1])
        self.assertIsNotNone(reserve(state, now=NOW + 86400)[1])
        conflicting = dict(HINT, musicbrainzId=M2)
        self.assertIsNone(reserve(scheduler.empty(), [HINT, conflicting, OTHER])[1])

    def test_revoked_pair_never_researched(self):
        state, ticket = reserve(scheduler.empty())
        state = complete(state, ticket, Transport())
        state["admissions"] = registry.revoke(state["admissions"],
                                             wikidata_id=Q, musicbrainz_id=M)
        self.assertIsNone(reserve(state, [HINT], now=NOW + 86400)[1])


if __name__ == "__main__":
    unittest.main()
