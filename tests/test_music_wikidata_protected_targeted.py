"""Protected targeted reviews replay only bounded raw source responses."""
import copy
import unittest
from scripts import music_wikidata_protected_targeted as adapter
from test_music_targeted_single_source_review import inputs, directory, fresh
from test_music_targeted_admission_plan import DAY
from test_music_international_admission_contract import Q, WD
from test_music_wikidata_remote_lease import NOW


def target(args):
    return adapter.planner.plan(*args, today=DAY, limit=1,
                                route="wikidata_only")["candidates"][0]


class ProtectedTargetedTests(unittest.TestCase):
    def test_raw_transcript_replayed_into_exact_admission(self):
        args = inputs()
        before = copy.deepcopy(args)
        request, calls = directory(fresh())
        transcript = adapter.collect(args, today=DAY, request=request)
        result, delay = adapter.replay(args, transcript, today=DAY,
                                       target=target(args), now=NOW)
        self.assertEqual(len(calls), 3)
        self.assertEqual(result["status"], "admission_proposed")
        self.assertEqual(set(result["registry"]["artists"]), {"wikidata:"+Q})
        self.assertEqual(delay, 0)
        self.assertEqual(args, before)

    def test_missing_genre_updates_only_attempt_memory(self):
        args = inputs()
        raw = fresh()
        raw["claims"].pop("P136")
        transcript = adapter.collect(args, today=DAY, request=directory(raw)[0])
        result, _ = adapter.replay(args, transcript, today=DAY,
                                   target=target(args), now=NOW)
        self.assertEqual(result["status"], "evidence_unconfirmed")
        self.assertEqual(result["registry"], args[2])
        self.assertIn(Q, result["nameMemory"][adapter.attempts.FIELD])

    def test_replay_refuses_changed_request_missing_or_extra_response(self):
        args = inputs()
        good = adapter.collect(args, today=DAY, request=directory(fresh())[0])
        for mode in ("changed", "missing", "extra"):
            bad = copy.deepcopy(good)
            if mode == "changed":
                bad["rows"][0]["params"]["search"] = "Other"
            elif mode == "missing":
                bad["rows"].pop()
            else:
                bad["rows"].append(copy.deepcopy(bad["rows"][-1]))
            with self.assertRaises(ValueError):
                adapter.replay(args, bad, today=DAY, target=target(args), now=NOW)

    def test_new_link_does_not_authorize_admission(self):
        args = inputs()
        transcript = adapter.collect(args, today=DAY, request=directory(WD)[0])
        result, _ = adapter.replay(args, transcript, today=DAY,
                                   target=target(args), now=NOW)
        self.assertEqual(result["status"], "reciprocal_required")
        self.assertEqual(result["registry"], args[2])

    def test_http_hold_respects_retry_after_without_artist_mutation(self):
        from urllib.error import HTTPError
        args = inputs()
        def request(_):
            raise HTTPError("https://www.wikidata.org/", 429, "held",
                            {"Retry-After": "7200"}, None)
        transcript = adapter.collect(args, today=DAY, request=request)
        result, delay = adapter.replay(args, transcript, today=DAY,
                                       target=target(args), now=NOW)
        self.assertEqual(result, {"status": "service_held"})
        self.assertEqual(delay, 7200)
        self.assertEqual(transcript["rows"], [])


    def test_festival_only_candidate_uses_fresh_source_and_parent_replay(self):
        from test_music_targeted_admission_plan import festival_catalogue
        args=inputs()
        args[0]["items"].clear()
        args=(*args,festival_catalogue("Example Band"))
        request,calls=directory(fresh())
        transcript=adapter.collect(args,today=DAY,request=request)
        selected=target(args)
        self.assertTrue(selected["festivalNomination"])
        self.assertEqual(selected["distinctBlockedDates"],0)
        result,delay=adapter.replay(args,transcript,today=DAY,target=selected,now=NOW)
        self.assertEqual(result["status"],"admission_proposed")
        self.assertEqual(delay,0)
        self.assertEqual(len(calls),3)
        self.assertFalse(result["eventPublicationAllowed"])

    def test_festival_membership_never_substitutes_for_individual_genre(self):
        from test_music_targeted_admission_plan import festival_catalogue
        args=inputs()
        args[0]["items"].clear()
        args=(*args,festival_catalogue("Example Band"))
        raw=fresh()
        raw["claims"].pop("P136")
        transcript=adapter.collect(args,today=DAY,request=directory(raw)[0])
        result,_=adapter.replay(args,transcript,today=DAY,target=target(args),now=NOW)
        self.assertEqual(result["status"],"evidence_unconfirmed")
        self.assertEqual(result["registry"],args[2])


    def test_historical_only_admission_requires_fresh_individual_proof(self):
        from test_music_targeted_admission_plan import historical_catalogue
        args=inputs()
        args[0]["items"].clear()
        args=(*args,None,historical_catalogue("Example Band"))
        selected=target(args)
        self.assertTrue(selected["historicalNomination"])
        for has_genre in (True,False):
            raw=fresh()
            if not has_genre:
                raw["claims"].pop("P136")
            request,calls=directory(raw)
            transcript=adapter.collect(args,today=DAY,request=request)
            result,delay=adapter.replay(args,transcript,today=DAY,target=selected,now=NOW)
            self.assertEqual(result["status"],"admission_proposed" if has_genre else "evidence_unconfirmed")
            self.assertEqual(len(calls),3)
            self.assertFalse(result["eventPublicationAllowed"])
            self.assertEqual(delay,0)
            if not has_genre:
                self.assertEqual(result["registry"],args[2])

    def test_booking_only_uses_fresh_source_and_parent_replay(self):
        args = inputs()
        args[0]["items"].clear()
        args = (*args, None, None, ["Example Band"])
        selected = target(args)
        self.assertTrue(selected["bookingNomination"])
        self.assertEqual(selected["distinctBlockedDates"], 0)
        for has_genre in (True, False):
            raw = fresh()
            if not has_genre:
                raw["claims"].pop("P136")
            request, calls = directory(raw)
            transcript = adapter.collect(args, today=DAY, request=request)
            result, delay = adapter.replay(args, transcript, today=DAY,
                                           target=selected, now=NOW)
            self.assertEqual(result["status"], "admission_proposed" if has_genre
                             else "evidence_unconfirmed")
            self.assertEqual(len(calls), 3)
            self.assertEqual(delay, 0)
            self.assertFalse(result["eventPublicationAllowed"])
            if not has_genre:
                self.assertEqual(result["registry"], args[2])

    def test_wacken_only_uses_fresh_source_and_parent_replay(self):
        args = inputs()
        args[0]["items"].clear()
        args = (*args, None, None, [], ["Example Band"])
        selected = target(args)
        self.assertTrue(selected["wackenNomination"])
        self.assertEqual(selected["distinctBlockedDates"], 0)
        for has_genre in (True, False):
            raw = fresh()
            if not has_genre:
                raw["claims"].pop("P136")
            request, calls = directory(raw)
            transcript = adapter.collect(args, today=DAY, request=request)
            result, delay = adapter.replay(args, transcript, today=DAY,
                                           target=selected, now=NOW)
            self.assertEqual(result["status"], "admission_proposed" if has_genre
                             else "evidence_unconfirmed")
            self.assertEqual(len(calls), 3)
            self.assertEqual(delay, 0)
            self.assertFalse(result["eventPublicationAllowed"])
            if not has_genre:
                self.assertEqual(result["registry"], args[2])

    def test_summer_breeze_only_uses_fresh_source_and_parent_replay(self):
        args = inputs()
        args[0]["items"].clear()
        args = (*args, None, None, [], [], ["Example Band"])
        selected = target(args)
        self.assertTrue(selected["summerBreezeNomination"])
        self.assertEqual(selected["distinctBlockedDates"], 0)
        for has_genre in (True, False):
            raw = fresh()
            if not has_genre:
                raw["claims"].pop("P136")
            request, calls = directory(raw)
            transcript = adapter.collect(args, today=DAY, request=request)
            result, delay = adapter.replay(args, transcript, today=DAY,
                                           target=selected, now=NOW)
            self.assertEqual(result["status"], "admission_proposed" if has_genre
                             else "evidence_unconfirmed")
            self.assertEqual(len(calls), 3)
            self.assertEqual(delay, 0)
            self.assertFalse(result["eventPublicationAllowed"])
            if not has_genre:
                self.assertEqual(result["registry"], args[2])
