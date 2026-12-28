"""No-network independent directory and generic discovery integration."""
import datetime as dt
import unittest
from unittest import mock
from urllib.error import HTTPError

import open_world_wikidata as wd
import open_world_frontier as frontier
import open_world_site_research as sites
from test_open_world_musicbrainz import DAY, NAME, URL, registry


def statement(value):
    return {"rank": "normal", "mainsnak": {
        "snaktype": "value", "datavalue": {"value": value}}}


def request(params):
    if params["action"] == "wbsearchentities":
        assert params["search"] == NAME
        return {"search": [{"id": "Q123", "label": NAME}]}
    assert params["ids"] == "Q123"
    return {"entities": {"Q123": {
        "id": "Q123", "labels": {"en": {"value": NAME}},
        "claims": {"P31": [statement({"id": "Q215380"})],
                   "P136": [statement({"id": "Q1"})],
                   "P856": [statement(URL), statement("http://insecure.example/"),
                            statement("https://127.0.0.1/"),
                            statement("https://host.internal/"),
                            statement("https://unsafe.example.org:443/"),
                            statement("https://[::1]/")]}}}}


class WikidataResearchTests(unittest.TestCase):
    def test_oversized_identity_is_held_without_blocking_next_artist(self):
        reg = registry()
        reg["items"]["lead"]["candidate"]["officialArtistNames"] = ["Act A", "Act B", "Act C"]
        calls = []
        def bounded(*args):
            name = args[0]["search"]
            calls.append(name)
            if "Act A" in name:
                raise wd.mb.OversizedDirectoryResponse("private detail never retained")
            return {"search": []}
        result = wd.build(reg, DAY, request=bounded)
        self.assertEqual(result["namesChecked"], 3)
        self.assertEqual(result["reasonCounts"], {"response_too_large": 1, "not_found": 2})
        held = result["entries"]["act a"]
        self.assertEqual(held["status"], "response_too_large")
        self.assertFalse(held["identityVerified"])
        self.assertFalse(held["publicationAllowed"])
        self.assertNotIn("homepageHints", held)
        self.assertNotIn("genres", held)
        self.assertNotIn("private detail", str(result))
        self.assertIsNone(result["serviceFailureKind"])
        cached = wd.build(reg, DAY, prior=result,
                                request=lambda *a: self.fail("same-day retry"))
        self.assertEqual(cached["namesChecked"], 0)

    def test_repeated_oversized_responses_stop_at_two_and_keep_other_names_due(self):
        reg = registry()
        reg["items"]["lead"]["candidate"]["officialArtistNames"] = ["Act A", "Act B", "Act C"]
        def oversized(*args):
            raise wd.mb.OversizedDirectoryResponse("bounded")
        result = wd.build(reg, DAY, request=oversized)
        self.assertEqual(result["namesChecked"], 2)
        self.assertEqual(result["serviceFailureKind"], "oversized_response")
        self.assertEqual(set(result["entries"]), {"act a", "act b"})
        self.assertEqual(result["serviceRetryAfterKey"], "act b")
        recovered = wd.build(reg, DAY, prior=result,
                                request=lambda *a: {"search": []},
                                clock=lambda: result['serviceNotBefore'])
        self.assertEqual(recovered["namesChecked"], 1)
        self.assertEqual(recovered["entries"]["act c"]["status"], "not_found")
        self.assertFalse(recovered["publicationAllowed"])

    def test_maxlag_and_rate_limit_are_service_wide_stops(self):
        for kind in ("maxlag", "ratelimited", "readonly", "api_error"):
            reg = registry()
            reg["items"]["lead"]["candidate"]["officialArtistNames"] = ["Act A", "Act B"]
            def unavailable(*args):
                raise wd.mb.DirectoryServiceError(kind)
            result = wd.build(reg, DAY, request=unavailable)
            self.assertEqual(result["namesChecked"], 1)
            self.assertEqual(result["serviceFailureKind"], kind)
            self.assertEqual(result["entries"], {})
            self.assertEqual(result["serviceRetryAfterKey"], "act a")

    def test_directory_independent_of_musicbrainz_and_safe_handoff(self):
        result = wd.build(registry(), DAY, request=request)
        entry = result["entries"][NAME.casefold()]
        self.assertEqual(entry["qid"], "Q123")
        self.assertEqual(entry["homepageHints"], [URL])
        self.assertNotIn("genres", entry)
        self.assertFalse(entry["identityVerified"])
        self.assertFalse(result["publicationAllowed"])
        self.assertEqual(result["approvalsProposed"], 0)
        row = {"key": frontier.identity("artist", NAME), "name": NAME,
               "researchOnly": True}
        report = {"schema": frontier.SCHEMA, "publicationAllowed": False,
                  "artistResearch": [row], "venueResearch": []}
        seeds = sites.select_sources(report, registry(), DAY,
                                     wikidata=result)
        self.assertEqual([s["url"] for s in seeds], [URL])
        self.assertFalse(seeds[0]["claimedOfficial"])
        entry["identityVerified"] = True
        self.assertEqual(sites.select_sources(report, registry(), DAY,
                                             wikidata=result), [])

    def test_incomplete_never_gets_homepage(self):
        def incomplete(params):
            self.assertEqual(params["action"], "wbsearchentities")
            return {"search": [{"id": "Q123", "label": NAME}],
                    "search-continue": 20}
        self.assertEqual(wd.research(NAME, incomplete),
                         {"status": "ambiguous_or_incomplete"})

    def test_explicit_nonperformer_collision_is_only_navigation_hint(self):
        for kind in ("Q11424", "Q482994", "Q7366", "Q4167410"):
            with self.subTest(kind=kind):
                def collision(params):
                    if params["action"] == "wbsearchentities":
                        return {"search": [{"id": "Q123", "label": NAME},
                                            {"id": "Q124", "label": NAME}]}
                    self.assertEqual(params["ids"], "Q123|Q124")
                    data = request({**params, "ids": "Q123"})
                    data["entities"]["Q124"] = {
                        "id": "Q124", "labels": {"en": {"value": NAME}},
                        "claims": {"P31": [statement({"id": kind})],
                                   "P856": [statement("https://unrelated.example/")]}}
                    return data
                result = wd.build(registry(), DAY, request=collision)
                entry = result["entries"][NAME.casefold()]
                self.assertEqual(entry["qid"], "Q123")
                self.assertEqual(entry["homepageHints"], [URL])
                self.assertFalse(entry["identityVerified"])
                self.assertFalse(entry["publicationAllowed"])
                self.assertEqual(result["approvalsProposed"], 0)

    def test_musical_or_unresolved_collision_stays_held(self):
        for kinds in (["Q215380"], ["Q5"], ["Q999"], [], None):
            with self.subTest(kinds=kinds):
                def collision(params):
                    if params["action"] == "wbsearchentities":
                        return {"search": [{"id": "Q123", "label": NAME},
                                            {"id": "Q124", "label": NAME}]}
                    data = request({**params, "ids": "Q123"})
                    if kinds is not None:
                        data["entities"]["Q124"] = {
                            "id": "Q124", "labels": {"en": {"value": NAME}},
                            "claims": {"P31": [statement({"id": k}) for k in kinds]}}
                    return data
                self.assertEqual(wd.research(NAME, collision),
                                 {"status": "ambiguous_or_incomplete"})

    def test_nonmusical_homonym_held(self):
        def wrong(params):
            data = request(params)
            if params["action"] == "wbgetentities":
                data["entities"]["Q123"]["claims"]["P31"] = [statement({"id": "Q5"})]
                data["entities"]["Q123"]["claims"].pop("P136")
            return data
        self.assertEqual(wd.research(NAME, wrong), {"status": "identity_held"})

    def test_failure_rotates_and_preserves_memory(self):
        reg = registry()
        reg["items"]["lead"]["candidate"]["officialArtistNames"] = ["Act A", "Act B"]
        def unavailable(params):
            raise HTTPError("https://example.org", 503, "unavailable", {}, None)
        first = wd.build(reg, DAY, request=unavailable)
        second = wd.build(reg, DAY, prior=first, request=unavailable,
                          clock=lambda: first['serviceNotBefore'])
        self.assertEqual(first["serviceRetryAfterKey"], "act a")
        self.assertEqual(second["serviceRetryAfterKey"], "act b")
        self.assertEqual(second["entries"], {})
        self.assertEqual(second["serviceFailureKind"], "http_503")
        self.assertNotIn("example.org", str(second))

    def test_success_cached_and_budget_bounded(self):
        first = wd.build(registry(), DAY, request=request)
        second = wd.build(registry(), DAY, prior=first,
                          request=lambda *a: self.fail("cached"))
        self.assertEqual(second["namesChecked"], 0)
        self.assertEqual(second["entries"], first["entries"])
        with self.assertRaises(ValueError):
            wd.build(registry(), DAY, limit=wd.MAX_NAMES + 1)


    def test_bounded_expansion_and_deferred_names_remain_due(self):
        reg = registry()
        reg["items"]["lead"]["candidate"]["officialArtistNames"] = [
            f"Act {i:02d}" for i in range(40)]
        def empty(params):
            return {"search": []}
        full = wd.build(reg, DAY, request=empty)
        self.assertEqual(full["namesChecked"], 24)
        self.assertEqual(full["reviewDeferredByTimeBudget"], 0)
        with mock.patch.object(wd.time, "monotonic", side_effect=[0, 0, 1, 2, 3, 3]):
            partial = wd.build(reg, DAY, request=empty, max_seconds=3)
        self.assertEqual(partial["namesChecked"], 3)
        self.assertEqual(partial["reviewDeferredByTimeBudget"], 21)
        self.assertEqual(len(partial["entries"]), 3)
        resumed = wd.build(reg, DAY, prior=partial, request=empty)
        self.assertEqual(resumed["dueNames"], 37)
        self.assertEqual(resumed["namesChecked"], 24)
        self.assertEqual(len(resumed["entries"]), 27)
        self.assertFalse(resumed["publicationAllowed"])
        self.assertEqual(resumed["approvalsProposed"], 0)
        for bad in (0, True, 121):
            with self.assertRaises(ValueError):
                wd.build(reg, DAY, request=empty, max_seconds=bad)

    def test_retry_after_persisted_from_response_and_no_early_request(self):
        now = 1796280000
        times = iter((now, now+10))
        def limited(params):
            raise HTTPError("https://example.org", 429, "limited",
                            {"Retry-After": "7200"}, None)
        first = wd.build(registry(), DAY, request=limited, clock=lambda: next(times))
        self.assertEqual(first["serviceHoldObservedAt"], now+10)
        self.assertEqual(first["serviceNotBefore"], now+7210)
        held = wd.build(registry(), DAY, prior=first,
                        request=lambda *a: self.fail("early request"),
                        clock=lambda: now+7209)
        self.assertEqual(held["namesChecked"], 0)
        self.assertEqual(held["serviceNotBefore"], first["serviceNotBefore"])
        self.assertEqual(held["serviceFailureKind"], "http_429")
        recovered = wd.build(registry(), DAY, prior=held, request=request,
                             clock=lambda: now+7210)
        self.assertEqual(recovered["serviceNotBefore"], 0)
        self.assertIsNone(recovered["serviceFailureKind"])

    def test_legacy_hold_migrated_without_request(self):
        now = 1796280000
        prior = {"schema": wd.SCHEMA, "publicationAllowed": False,
                 "approvalsProposed": 0, "entries": {},
                 "serviceFailureKind": "maxlag", "serviceRetryAfterKey": "act a"}
        result = wd.build(registry(), DAY, prior=prior,
                          request=lambda *a: self.fail("legacy request"),
                          clock=lambda: now)
        self.assertEqual(result["serviceNotBefore"], now+3600)
        self.assertEqual(result["serviceHoldObservedAt"], now)
        self.assertEqual(result["namesChecked"], 0)
        self.assertFalse(result["publicationAllowed"])

    def test_http_date_and_invalid_hold(self):
        from email.utils import format_datetime
        now = 1796280000
        date = dt.datetime.fromtimestamp(now+9000, dt.timezone.utc)
        self.assertEqual(wd.retry_delay(format_datetime(date, usegmt=True), now), 9000)
        self.assertEqual(wd.retry_delay("invalid", now), 3600)
        prior = {"schema": wd.SCHEMA, "publicationAllowed": False,
                 "approvalsProposed": 0, "entries": {},
                 "serviceFailureKind": "maxlag", "serviceRetryAfterKey": "act a",
                 "serviceNotBefore": now, "serviceHoldObservedAt": now}
        with self.assertRaises(ValueError):
            wd.build(registry(), DAY, prior=prior, clock=lambda: now)


class FestivalNameBudgetTests(unittest.TestCase):
    def catalogue(self, lineup):
        day = (DAY+dt.timedelta(days=10)).isoformat()
        return {"schema":1,"festivals":[{"slug":"festival","status":"Confirmé",
                "startDate":day,"endDate":day,"lineup":lineup}]}

    def test_existing_budget_and_concert_priority(self):
        reg=registry()
        reg["items"]["lead"]["candidate"]["officialArtistNames"]=[
            f"Concert {i:02}" for i in range(40)]
        names=[f"Festival {i:02}" for i in range(40)]
        calls=[]
        def empty(params):
            calls.append(params["search"])
            return {"search":[]}
        result=wd.build(reg,DAY,festivals=self.catalogue(names),request=empty)
        # Each name is searched independently in French and English.
        self.assertEqual(result["namesChecked"],24)
        self.assertEqual(len(set(calls)),24)
        self.assertEqual(len(calls),48)
        self.assertEqual(sum(n.startswith("Festival") for n in set(calls)),6)
        self.assertEqual(sum(n.startswith("Concert") for n in set(calls)),18)
        self.assertFalse(result["publicationAllowed"])
        self.assertTrue(all(not row["identityVerified"] for row in result["entries"].values()))

    def test_deduplication_cancelled_past_and_folded_collision(self):
        cat=self.catalogue(["New Band","New Band","Bänd","Band","TBA","Existing"])
        cat["festivals"] += [dict(cat["festivals"][0],slug="past",
                                  startDate="2020-01-01",endDate="2020-01-01",
                                  lineup=["Past Band"]),
                             dict(cat["festivals"][0],slug="cancelled",status="Annulé",
                                  lineup=["Cancelled Band"])]
        self.assertEqual(set(wd.festival_tasks(cat,DAY,{"existing":(0,0,"Existing")})),
                         {"new band"})

    def test_cached_and_service_hold_reused(self):
        reg={"schema":"grossesondes.concert.intake.v1","items":{}}
        cat=self.catalogue(["Festival A","Festival B"])
        first=wd.build(reg,DAY,festivals=cat,request=lambda p:{"search":[]})
        self.assertEqual(first["namesChecked"],2)
        second=wd.build(reg,DAY,festivals=cat,prior=first,
                        request=lambda p:self.fail("cached"))
        self.assertEqual(second["namesChecked"],0)
        def unavailable(p):
            raise HTTPError("https://example.org",429,"limited",{"Retry-After":"7200"},None)
        held=wd.build(reg,DAY,festivals=cat,request=unavailable,clock=lambda:1796280000)
        self.assertEqual(held["namesChecked"],1)
        again=wd.build(reg,DAY,festivals=cat,prior=held,clock=lambda:1796280001,
                       request=lambda p:self.fail("early request"))
        self.assertEqual(again["namesChecked"],0)
        self.assertEqual(again["serviceNotBefore"],held["serviceNotBefore"])


class HistoricalNameBudgetTests(unittest.TestCase):
    def archive(self, names):
        return {"schema":2,"knownFestivals":[{"slug":"archive","startDate":"2024-06-01",
                "endDate":"2024-06-02","source":"https://festival.example.org/2024",
                "lineup":names}]}

    def test_existing_festival_quarter_shared_with_history(self):
        reg=registry()
        reg["items"]["lead"]["candidate"]["officialArtistNames"]=[
            f"Concert {i:02}" for i in range(40)]
        future=FestivalNameBudgetTests().catalogue([f"Future {i:02}" for i in range(40)])
        old=self.archive([f"History {i:02}" for i in range(40)])
        calls=[]
        def empty(params):
            calls.append(params["search"])
            return {"search":[]}
        result=wd.build(reg,DAY,festivals=future,archive=old,request=empty)
        self.assertEqual(result["namesChecked"],24)
        self.assertEqual(len(calls),48)
        self.assertEqual(sum(n.startswith("Concert") for n in set(calls)),18)
        self.assertEqual(sum(n.startswith("Future") for n in set(calls)),4)
        self.assertEqual(sum(n.startswith("History") for n in set(calls)),2)
        self.assertFalse(result["publicationAllowed"])

    def test_archive_only_uses_at_most_existing_quarter(self):
        reg={"schema":"grossesondes.concert.intake.v1","items":{}}
        result=wd.build(reg,DAY,archive=self.archive([f"History {i}" for i in range(20)]),
                        request=lambda p:{"search":[]})
        self.assertEqual(result["namesChecked"],6)
        self.assertEqual(result["dueNames"],20)
        self.assertEqual(len(result["entries"]),6)

    def test_history_deduplication_and_collision_with_live_names(self):
        old=self.archive(["Existing","Bänd","Band","Arc","New","New","TBA"])
        existing={"existing":(0,0,"Existing"),"arc":(2,0,"Arc")}
        self.assertEqual(set(wd.historical_tasks(old,DAY,existing)),{"new"})

    def test_legacy_festival_hypothesis_refresh_once_without_shortening_hold(self):
        reg={"schema":"grossesondes.concert.intake.v1","items":{}}
        old=self.archive(["History Band"])
        prior={"schema":wd.SCHEMA,"publicationAllowed":False,"approvalsProposed":0,
               "entries":{"history band":{"status":"hypothesis","qid":"Q123",
                          "artistName":"History Band","checkedAt":DAY.isoformat(),
                          "identityVerified":False,"publicationAllowed":False}}}
        refreshed=wd.build(reg,DAY,prior=prior,archive=old,request=lambda p:{"search":[]})
        self.assertEqual(refreshed["namesChecked"],1)
        self.assertEqual(wd.build(reg,DAY,prior=refreshed,archive=old,
                         request=lambda p:self.fail("cached"))["namesChecked"],0)
        def unavailable(p):
            raise HTTPError("https://example.org",429,"limited",{"Retry-After":"7200"},None)
        held=wd.build(reg,DAY,archive=old,request=unavailable,clock=lambda:1796280000)
        again=wd.build(reg,DAY,prior=held,archive=old,clock=lambda:1796280001,
                       request=lambda p:self.fail("early request"))
        self.assertEqual(again["namesChecked"],0)
        self.assertEqual(again["serviceNotBefore"],held["serviceNotBefore"])


class BookingNameBudgetTests(unittest.TestCase):
    def test_booking_uses_two_existing_names_and_preserves_festival_share(self):
        reg=registry()
        reg["items"]["lead"]["candidate"]["officialArtistNames"]=[
            f"Concert {i:02}" for i in range(40)]
        future=FestivalNameBudgetTests().catalogue([f"Festival {i:02}" for i in range(40)])
        old=HistoricalNameBudgetTests().archive([f"History {i:02}" for i in range(40)])
        labels=[f"Booking {i:02}" for i in range(20)] + ["Concert 00","Festival 00"]
        calls=[]
        def empty(params):
            calls.append(params["search"])
            return {"search":[]}
        result=wd.build(reg,DAY,festivals=future,archive=old,booking_names=labels,request=empty)
        self.assertEqual(result["namesChecked"],24)
        self.assertEqual(len(calls),48)
        self.assertEqual(sum(n.startswith("Booking") for n in set(calls)),2)
        self.assertEqual(sum(n.startswith("Festival") for n in set(calls)),4)
        self.assertEqual(sum(n.startswith("History") for n in set(calls)),2)
        self.assertEqual(sum(n.startswith("Concert") for n in set(calls)),16)
        self.assertFalse(result["publicationAllowed"])
        self.assertTrue(all(not row["identityVerified"] for row in result["entries"].values()))

    def test_booking_only_cached_and_service_hold(self):
        reg={"schema":"grossesondes.concert.intake.v1","items":{}}
        labels=["Booking A","Booking B","Booking C"]
        first=wd.build(reg,DAY,booking_names=labels,request=lambda p:{"search":[]})
        self.assertEqual(first["namesChecked"],2)
        self.assertEqual(first["dueNames"],3)
        second=wd.build(reg,DAY,booking_names=labels,prior=first,request=lambda p:{"search":[]})
        self.assertEqual(second["namesChecked"],1)
        self.assertEqual(wd.build(reg,DAY,booking_names=labels,prior=second,
                         request=lambda p:self.fail("cached"))["namesChecked"],0)
        def unavailable(p):
            raise HTTPError("https://example.org",429,"limited",{"Retry-After":"7200"},None)
        held=wd.build(reg,DAY,booking_names=labels,request=unavailable,clock=lambda:1796280000)
        again=wd.build(reg,DAY,booking_names=labels,prior=held,clock=lambda:1796280001,
                       request=lambda p:self.fail("early request"))
        self.assertEqual(again["namesChecked"],0)
        self.assertEqual(again["serviceNotBefore"],held["serviceNotBefore"])


if __name__ == "__main__":
    unittest.main()
