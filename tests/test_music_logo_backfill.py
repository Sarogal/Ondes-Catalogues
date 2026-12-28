"""Offline backfill scheduling, source identity and shared client hold tests."""
import copy
import datetime as dt
import unittest

from scripts import music_logo_backfill as backfill
from scripts import music_wikidata_protected_logo_backfill as adapter
from scripts import music_international_admission_registry as registry
from scripts import music_international_admission_client as client
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre
from test_music_international_admission_contract import WD, MB, Q, M, item, external

DAY = dt.date(2026, 12, 15)


def state():
    return registry.admit(registry.empty(), WD, MB, expected_qid=Q, expected_mbid=M,
                          today=DAY, genre_attested=genre)


def logo(name):
    return {"rank":"normal","mainsnak":{"property":"P154","snaktype":"value",
        "datatype":"commonsMedia","datavalue":{"type":"string","value":name}}}


class LogoBackfillTests(unittest.TestCase):
    def test_one_nominal_daily_logo_opportunity_survives_archive_preference(self):
        from scripts import music_wikidata_autonomous_cycle as cycle
        start = int(dt.datetime.combine(DAY, dt.time(0,49), tzinfo=dt.timezone.utc).timestamp())
        slots = [start+i*7200 for i in range(12)]
        for delay in (0, 1200, 3600, 7199):
            chosen = [i for i, now in enumerate(slots)
                      if backfill.priority_slot(now+delay)]
            self.assertEqual(chosen, [5])
            self.assertFalse(cycle.archive_preferred(
                {"status":"would_select", "lane":"name_research"}, now=slots[5]+delay))
        self.assertTrue(backfill.priority_slot(slots[5]+86400))
        self.assertFalse(backfill.priority_slot(slots[5]+7200))

    def test_select_only_admitted_groups_and_skip_known_batch_logo(self):
        a = state()
        self.assertEqual(backfill.select({},a,today=DAY),[Q])
        self.assertEqual(backfill.select({},a,today=DAY,batch={"reports":{"day":{
            "logoFileHints":[{"wikidataId":Q,"musicbrainzId":M}]}}}),[])
        a["artists"][Q]["artistType"]="Person"
        self.assertEqual(backfill.select({},a,today=DAY),[])
        self.assertEqual(backfill.select({},registry.empty(),today=DAY),[])

    def test_found_logo_keeps_other_memory_and_no_requery(self):
        a = state()
        raw = copy.deepcopy(WD)
        raw["claims"]["P154"] = [logo("Example logo.svg")]
        memory = {"entries":{"unrelated":{"name":"kept"}}}
        result = backfill.apply(memory,a,[Q],{Q:raw},today=DAY)
        self.assertEqual(result["entries"],memory["entries"])
        self.assertNotIn(backfill.FIELD,memory)
        self.assertEqual(result[backfill.FIELD]["groups"][Q]["commonsFilenames"],["Example logo.svg"])
        self.assertEqual(backfill.select(result,a,today=DAY+dt.timedelta(days=100)),[])

    def test_no_logo_and_changed_identity_are_not_promoted(self):
        a = state()
        for change,status in (({}, "no_logo"), ({"P434":[]}, "identity_unconfirmed"),
                              ({"P31":[item("P31","Q5")]}, "identity_unconfirmed")):
            raw = copy.deepcopy(WD)
            if change:
                raw["claims"]["P154"] = [logo("False logo.svg")]
                raw["claims"].update(change)
            result=backfill.apply({},a,[Q],{Q:raw},today=DAY)
            self.assertEqual(result[backfill.FIELD]["groups"][Q]["status"],status)
            self.assertEqual(backfill.select(result,a,today=DAY+dt.timedelta(days=89)),[])
            self.assertEqual(backfill.select(result,a,today=DAY+dt.timedelta(days=90)),[Q])

    def test_hold_spends_slot_but_does_not_invent_observation(self):
        class Held:
            def fetch_entities(self, ids):
                self.ids = ids
                raise client.ServiceHeld("wikidata","http_429",7200)
        transport=Held()
        report=adapter.collect([Q],transport=transport)
        self.assertEqual(transport.ids,[Q])
        self.assertEqual(report,{"entities":None,"retryAfter":7200})
        result=backfill.apply({},state(),[Q],None,today=DAY)
        self.assertEqual(result[backfill.FIELD]["groups"],{})
        self.assertEqual(backfill.select(result,state(),today=DAY),[])
        with self.assertRaises(ValueError):
            backfill.apply(result,state(),[Q],None,today=DAY)
        self.assertEqual(backfill.select(result,state(),today=DAY+dt.timedelta(days=1)),[Q])
        self.assertEqual(backfill.select(result,state(),today=DAY+dt.timedelta(days=2)),[Q])

    def test_completed_observation_keeps_two_day_interval_after_hold(self):
        a = state()
        held = backfill.apply({},a,[Q],None,today=DAY)
        next_day = DAY + dt.timedelta(days=1)
        result = backfill.apply(held,a,[Q],{Q:WD},today=next_day)
        checkpoint = backfill.read(result,today=next_day)
        self.assertFalse(backfill.attempt_due(checkpoint,today=next_day))
        self.assertFalse(backfill.attempt_due(checkpoint,today=next_day+dt.timedelta(days=1)))
        self.assertTrue(backfill.attempt_due(checkpoint,today=next_day+dt.timedelta(days=2)))
        self.assertEqual(backfill.select(result,a,today=next_day+dt.timedelta(days=89)),[])
        self.assertEqual(backfill.select(result,a,today=next_day+dt.timedelta(days=90)),[Q])

    def test_hold_after_prior_observation_uses_latest_attempt_only(self):
        a = state()
        prior = backfill.apply({},a,[Q],{Q:WD},today=DAY)
        later = DAY + dt.timedelta(days=90)
        held = backfill.apply(prior,a,[Q],None,today=later)
        self.assertEqual(held[backfill.FIELD]["groups"],prior[backfill.FIELD]["groups"])
        self.assertEqual(backfill.select(held,a,today=later),[])
        self.assertEqual(backfill.select(held,a,today=later+dt.timedelta(days=1)),[Q])

    def test_country_origin_uses_exact_claim_without_changing_logo(self):
        a = state()
        raw = copy.deepcopy(WD)
        raw["claims"]["P154"] = [logo("Example logo.svg")]
        raw["claims"]["P495"] = [item("P495", "Q142")]
        raw["claims"]["P27"] = [item("P27", "Q30")]
        result = backfill.apply({}, a, [Q], {Q: raw}, today=DAY)
        row = backfill.read(result, today=DAY)["groups"][Q]
        self.assertEqual(row["commonsFilenames"], ["Example logo.svg"])
        self.assertEqual(row[backfill.ORIGIN], {"Q142": DAY.isoformat()})
        self.assertEqual(backfill.country_origin(row, a["artists"][Q], today=DAY),
                         {"countryWikidataId": "Q142", "observedOn": DAY.isoformat(),
                          "sourceProperty": "P495", "sourceLicense": "CC0-1.0"})
        self.assertEqual(backfill.select(result, a, today=DAY+dt.timedelta(days=100)), [])

    def test_country_origin_conflict_preserves_first_observation(self):
        a = state()
        raw = copy.deepcopy(WD)
        raw["claims"]["P495"] = [item("P495", "Q142")]
        first = backfill.apply({}, a, [Q], {Q: raw}, today=DAY)
        next_day = DAY + dt.timedelta(days=90)
        raw["claims"]["P495"] = [item("P495", "Q30")]
        second = backfill.apply(first, a, [Q], {Q: raw}, today=next_day)
        row = backfill.read(second, today=next_day)["groups"][Q]
        self.assertEqual(row[backfill.ORIGIN], {"Q142": DAY.isoformat(), "Q30": next_day.isoformat()})
        self.assertIsNone(backfill.country_origin(row, a["artists"][Q], today=next_day))

    def test_country_bad_claim_and_unconfirmed_identity_do_not_leak(self):
        a = state()
        raw = copy.deepcopy(WD)
        raw["claims"]["P154"] = [logo("Example logo.svg")]
        raw["claims"]["P495"] = [item("P495", "Q142"), {"rank": "normal"}]
        row = backfill.apply({}, a, [Q], {Q: raw}, today=DAY)[backfill.FIELD]["groups"][Q]
        self.assertEqual(row["status"], "found")
        self.assertNotIn(backfill.ORIGIN, row)
        raw["claims"]["P495"] = [item("P495", "Q142")]
        raw["claims"]["P434"] = []
        row = backfill.apply({}, a, [Q], {Q: raw}, today=DAY)[backfill.FIELD]["groups"][Q]
        self.assertNotIn(backfill.ORIGIN, row)
        self.assertIsNone(backfill.country_origin(row, a["artists"][Q], today=DAY))

    def test_country_multiple_claims_not_projected_and_legacy_memory_valid(self):
        a = state()
        legacy = backfill.apply({}, a, [Q], {Q: WD}, today=DAY)
        self.assertNotIn(backfill.ORIGIN, backfill.read(legacy)["groups"][Q])
        raw = copy.deepcopy(WD)
        raw["claims"]["P495"] = [item("P495", "Q142"), item("P495", "Q30")]
        row = backfill.apply({}, a, [Q], {Q: raw}, today=DAY)[backfill.FIELD]["groups"][Q]
        self.assertIsNone(backfill.country_origin(row, a["artists"][Q], today=DAY))

    def test_partial_or_unadmitted_response_refused(self):
        for selected,response in (([Q],{}),(["Q999"],{"Q999":WD})):
            with self.assertRaises(ValueError):
                backfill.apply({},state(),selected,response,today=DAY)

    def test_one_transport_call_and_exact_qids(self):
        class Transport:
            def __init__(self):
                self.calls=[]
            def fetch_entities(self, ids):
                self.calls.append(ids)
                return {Q:WD}
        transport=Transport()
        self.assertEqual(adapter.collect([Q],transport=transport)["entities"],{Q:WD})
        self.assertEqual(transport.calls,[[Q]])


if __name__ == "__main__":
    unittest.main()
