"""Offline reservation-to-durable-state regression for rejected evidence."""
import copy
import json
import unittest

from scripts import music_international_admission_scheduler as scheduler
from scripts import music_international_admission_client as client
from test_music_international_admission_contract import WD, MB, Q, M, item, generic_publisher_genre_attested

NOW = 1798500000
KEY = scheduler.pair_key(Q, M)


class Transport:
    def __init__(self, wd, mb, error=None):
        self.wd, self.mb, self.error = wd, mb, error

    def fetch_pair(self, q, m):
        if self.error:
            raise self.error
        return self.wd, self.mb


def complete(wd=WD, mb=MB, error=None):
    original = scheduler.empty()
    reserved, ticket = scheduler.reserve(original, [{"wikidataId": Q, "musicbrainzId": M}], now=NOW)
    result = scheduler.complete(reserved, ticket, now=NOW+1,
                                genre_attested=generic_publisher_genre_attested,
                                transport=Transport(wd, mb, error))
    # Exercise the serialized registry format, not just the transient result.
    persisted = json.loads(json.dumps(result))
    scheduler.validate(persisted)
    return original, persisted


class UnconfirmedReasonTests(unittest.TestCase):
    def test_exact_refusal_reasons_fail_closed_and_keep_review_delay(self):
        missing_wd = copy.deepcopy(WD)
        del missing_wd["claims"]["P434"]
        no_genre = copy.deepcopy(WD)
        no_genre["claims"]["P136"] = [item("P136", "Q1")]
        scenarios = [
            (missing_wd, MB, "wikidata_link_mismatch"),
            (WD, dict(MB, relations=[]), "musicbrainz_link_mismatch"),
            (WD, dict(MB, type="Person"), "artist_type_mismatch"),
            (WD, dict(MB, name="Another Band"), "artist_name_mismatch"),
            (WD, dict(MB, genres=[{"name":"hardcore techno", "count":1}]), "electronic_genre_conflict"),
            (WD, dict(MB, genres=[{"name":"jazz", "count":1}]), "other_genre_review"),
            (no_genre, dict(MB, genres=[]), "no_supported_genre"),
            (WD, dict(MB, genres=[{"name":"heavy metal", "count":0}]), "invalid_or_conflicting_evidence"),
        ]
        for wd, mb, reason in scenarios:
            with self.subTest(reason=reason):
                original, result = complete(wd, mb)
                self.assertEqual(result["admissions"], original["admissions"])
                self.assertEqual(result["attempts"][KEY], {
                    "status":"unconfirmed", "retryAt":NOW+1+scheduler.REVIEW_COOLDOWN,
                    "unconfirmedReason":reason})
                self.assertIsNone(result["reservation"])
                self.assertFalse(result["eventPublicationAllowed"])
                self.assertEqual(result["dailyAttempts"], 1)
                _, ticket = scheduler.reserve(result, [{"wikidataId":Q, "musicbrainzId":M}],
                                              now=NOW+scheduler.MIN_INTERVAL+1)
                self.assertIsNone(ticket)

    def test_transport_failure_and_valid_admission_remain_distinct(self):
        _, held = complete(error=client.ServiceHeld("musicbrainz", "http_503"))
        self.assertEqual(held["attempts"][KEY]["diagnostic"], {"source":"musicbrainz", "reason":"http_503"})
        self.assertNotIn("unconfirmedReason", held["attempts"][KEY])
        self.assertEqual(held["nextAllowedAt"], NOW+1+scheduler.SERVICE_COOLDOWN)
        _, accepted = complete()
        self.assertEqual(accepted["attempts"][KEY]["status"], "accepted")
        self.assertNotIn("unconfirmedReason", accepted["attempts"][KEY])
        self.assertEqual(len(accepted["admissions"]["artists"]), 1)

    def test_legacy_state_and_unknown_exception_privacy(self):
        _, state = complete(error=ValueError("private source content"))
        self.assertEqual(state["attempts"][KEY]["unconfirmedReason"], "invalid_or_conflicting_evidence")
        self.assertNotIn("private source content", json.dumps(state))
        for bad in (None, [], "private source content"):
            altered = copy.deepcopy(state)
            altered["attempts"][KEY]["unconfirmedReason"] = bad
            with self.assertRaises(ValueError):
                scheduler.validate(altered)
        del state["attempts"][KEY]["unconfirmedReason"]
        scheduler.validate(state)
        _, accepted = complete()
        accepted["attempts"][KEY]["unconfirmedReason"] = "no_supported_genre"
        with self.assertRaises(ValueError):
            scheduler.validate(accepted)


if __name__ == "__main__":
    unittest.main()
