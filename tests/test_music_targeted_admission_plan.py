"""Read-only targeted admission plans do not qualify an artist."""
import copy
import datetime as dt
import unittest

from scripts import music_targeted_admission_plan as planner
from scripts import music_private_single_source_registry as single
from scripts import music_international_admission_registry as international

DAY = dt.date(2026, 12, 3)
MB = "12345678-1234-4234-8234-123456789abc"


def lead(name, day="2027-01-02", **updates):
    return {"status": "pending_review", "candidate": dict(
        {"officialArtistNames": [name], "date": day, "reviewBucket": "genre_unknown",
         "publicationAllowed": False, "reviewRequired": True}, **updates)}


def entry(name, qid, links=(), genres=("Q38848",), **updates):
    return dict({"artistName": name, "qid": qid, "status": "hypothesis",
                 "checkedAt": DAY.isoformat(), "identityVerified": False,
                 "publicationAllowed": False, "directoryReviewHints": {
                     "artistTypeHint": "Group", "musicbrainzIdHints": list(links),
                     "genreQidHints": list(genres), "identityAuthenticated": False,
                     "genreAuthenticated": False, "eventPublicationAllowed": False}}, **updates)


def run(leads, entries, *, ss=None, rs=None, limit=24, festivals=None, archive=None, booking_names=None, wacken_names=None, summer_breeze_names=None):
    intake = {"schema": "grossesondes.concert.intake.v1",
              "items": {str(i): v for i, v in enumerate(leads)}}
    memory = {"schema": planner.NAME_SCHEMA, "publicationAllowed": False,
              "approvalsProposed": 0, "entries": {str(i): v for i, v in enumerate(entries)}}
    ss = single.empty() if ss is None else ss
    rs = international.empty() if rs is None else rs
    before = copy.deepcopy((intake, memory, ss, rs, festivals, archive))
    result = planner.plan(intake, memory, ss, rs, festivals, archive, booking_names, wacken_names, summer_breeze_names, today=DAY, limit=limit)
    assert (intake, memory, ss, rs, festivals, archive) == before
    return result


class TargetedAdmissionPlanTests(unittest.TestCase):
    def test_priority_deduplicates_dates_and_keeps_authority_false(self):
        leads = [lead("One", "2026-12-10"), lead("Two"), lead("Two"),
                 lead("Two", "2027-02-02")]
        report = run(leads, [entry("One", "Q1"), entry("Two", "Q2")], limit=1)
        self.assertEqual(report["eligibleCandidates"], 2)
        self.assertEqual(report["candidates"][0]["artistNameHint"], "Two")
        self.assertEqual(report["candidates"][0]["distinctBlockedDates"], 2)
        self.assertTrue(all(report[k] is False for k in (
            "networkQualificationAllowed", "admissionAllowed", "eventPublicationAllowed")))

    def test_link_must_take_reciprocal_path_even_without_genre_hint(self):
        report = run([lead("One"), lead("Two")],
                     [entry("One", "Q1", [MB], []), entry("Two", "Q2")])
        self.assertEqual([r["route"] for r in report["candidates"]],
                         ["reciprocal", "wikidata_only"])

    def test_absence_of_projection_is_not_absence_of_link(self):
        rows = [entry("One", "Q1", directoryReviewHints=None),
                entry("Two", "Q2", genres=()), entry("Three", "Q3", checkedAt="2026-10-01")]
        self.assertEqual(run([lead(n) for n in ("One", "Two", "Three")], rows)["candidates"], [])

    def test_non_blockers_and_past_or_cancelled_events_are_excluded(self):
        leads = [lead("One", reviewBucket="venue_unknown"), lead("Two", "2026-11-30"),
                 lead("Three", cancellationNotice=True), lead("Four", officialArtistNames=[])]
        self.assertEqual(run(leads, [entry(n, f"Q{i}") for i, n in enumerate(
            ("One", "Two", "Three", "Four"), 1)])["candidates"], [])

    def test_collisions_including_non_target_names_are_withheld(self):
        for other in (entry("Other", "Q1"), entry("ONE", "Q2"),
                      entry("Other", "Q2", [MB])):
            first = entry("One", "Q1", [MB])
            self.assertEqual(run([lead("One")], [first, other])["candidates"], [])

    def test_revocations_in_either_registry_are_sticky(self):
        ss, rs = single.empty(), international.empty()
        ss["revoked"] = ["wikidata:Q1"]
        rs["revokedMusicBrainzIds"] = [MB]
        self.assertEqual(run([lead("One"), lead("Two")],
                             [entry("One", "Q1"), entry("Two", "Q2", [MB])],
                             ss=ss, rs=rs)["candidates"], [])

    def test_malformed_authority_is_rejected(self):
        row = entry("One", "Q1")
        row["directoryReviewHints"]["genreAuthenticated"] = True
        with self.assertRaises(ValueError):
            run([lead("One")], [row])

    def test_ties_prefer_nearest_date_then_name(self):
        report = run([lead("Z", "2026-12-10"), lead("A", "2027-02-02")],
                     [entry("A", "Q1"), entry("Z", "Q2")])
        self.assertEqual(report["candidates"][0]["artistNameHint"], "Z")


    def test_real_legacy_intake_lead_is_research_hint_only(self):
        record = lead("One")
        record["candidate"].pop("officialArtistNames")
        record["candidate"]["leadArtist"] = "Example Band + Guest"
        report = run([record], [entry("Example Band","Q1"),entry("Guest","Q2")])
        self.assertEqual(report["eligibleCandidates"],1)
        self.assertEqual(report["candidates"][0]["wikidataIdHint"],"Q1")
        self.assertFalse(report["admissionAllowed"])
        self.assertFalse(report["eventPublicationAllowed"])
        record["candidate"]["officialArtistNames"] = []
        self.assertEqual(run([record],[entry("Example Band","Q1")])["candidates"],[])
        record["candidate"]["officialArtistNames"] = ["Other Band"]
        self.assertEqual(run([record],[entry("Example Band","Q1")])["candidates"],[])


def festival_catalogue(*names):
    return {"schema":1,"festivals":[{"slug":"festival-2027","status":"Confirmé",
            "startDate":"2027-06-17","endDate":"2027-06-20","lineup":list(names)}]}


class FestivalTargetedAdmissionPlanTests(unittest.TestCase):
    def test_festival_names_nominate_without_fake_blocked_dates(self):
        report = run([], [entry("Example Band","Q1")],
                     festivals=festival_catalogue("Example Band"))
        self.assertEqual(report["eligibleCandidates"],1)
        row=report["candidates"][0]
        self.assertEqual(row["distinctBlockedDates"],0)
        self.assertIsNone(row["earliestBlockedDate"])
        self.assertTrue(row["festivalNomination"])
        self.assertEqual(row["earliestFestivalDate"],"2027-06-17")
        self.assertFalse(report["admissionAllowed"])

    def test_concert_blocker_priority_preserved(self):
        report=run([lead("Concert Band")],
                   [entry("Festival Band","Q1"),entry("Concert Band","Q2")],
                   festivals=festival_catalogue("Festival Band","Concert Band"))
        self.assertEqual([x["artistNameHint"] for x in report["candidates"]],
                         ["Concert Band","Festival Band"])
        self.assertEqual(report["candidates"][0]["distinctBlockedDates"],1)

    def test_invalid_festival_nominations_do_not_override_scope_or_revocations(self):
        cat=festival_catalogue("Ambiguous","Ambíguous","TBA","No Genre",
                               "Revoked","Linked","Past Band","Cancelled Band")
        cat["festivals"][0]["lineup"].remove("Past Band")
        cat["festivals"][0]["lineup"].remove("Cancelled Band")
        cat["festivals"] += [dict(cat["festivals"][0],slug="past",
                                  startDate="2020-06-17",endDate="2020-06-20",
                                  lineup=["Past Band"]),
                             dict(cat["festivals"][0],slug="cancelled",cancelled=True,
                                  lineup=["Cancelled Band"])]
        ss=single.empty()
        ss["revoked"]=["wikidata:Q4"]
        rows=[entry("Ambiguous","Q1"),entry("TBA","Q2"),
              entry("No Genre","Q3",genres=()),entry("Revoked","Q4"),
              entry("Linked","Q5",[MB]),entry("Past Band","Q6"),
              entry("Cancelled Band","Q7")]
        report=run([],rows,ss=ss,festivals=cat)
        self.assertEqual([r["route"] for r in report["candidates"]],["reciprocal"])
        self.assertEqual(report["candidates"][0]["artistNameHint"],"Linked")

    def test_missing_projection_or_stale_name_never_selected(self):
        rows=[entry("One","Q1",directoryReviewHints=None),
              entry("Two","Q2",checkedAt="2026-10-01")]
        self.assertEqual(run([],rows,festivals=festival_catalogue("One","Two"))["candidates"],[])


def historical_catalogue(*names):
    return {"schema":2,"knownFestivals":[{"slug":"festival-2024",
             "startDate":"2024-06-01","endDate":"2024-06-02",
             "source":"https://festival.example.org/2024","lineup":list(names)}]}


class HistoricalTargetedAdmissionPlanTests(unittest.TestCase):
    def test_past_nomination_has_no_future_date_or_publication_authority(self):
        report=run([], [entry("Example Band","Q1")],
                   archive=historical_catalogue("Example Band"))
        row=report["candidates"][0]
        self.assertTrue(row["historicalNomination"])
        self.assertEqual(row["latestHistoricalDate"],"2024-06-02")
        self.assertEqual(row["distinctBlockedDates"],0)
        self.assertIsNone(row["earliestBlockedDate"])
        self.assertIsNone(row["earliestFestivalDate"])
        self.assertFalse(report["admissionAllowed"])

    def test_concert_and_future_festival_remain_prioritary(self):
        rows=[entry("Historical","Q1"),entry("Future","Q2"),entry("Concert Band","Q3")]
        report=run([lead("Concert Band")],rows,festivals=festival_catalogue("Future"),
                   archive=historical_catalogue("Historical"))
        self.assertEqual([x["artistNameHint"] for x in report["candidates"]],
                         ["Concert Band","Future","Historical"])
        self.assertEqual(report["candidates"][0]["distinctBlockedDates"],1)

    def test_backlog_rank_applies_only_to_eligible_historical_work(self):
        archive=historical_catalogue("Small Recent", "Existing")
        recent=archive["knownFestivals"][0]
        archive["knownFestivals"].append(dict(recent, slug="large-history",
            startDate="2001-06-01", endDate="2001-06-02", lineup=[
                "Big Old", "Shared", "Extra A", "Extra B", "Revoked", "Ambiguous", "Ambíguous"]))
        recent["lineup"].append("Shared")
        from automation.concerts.festival_music_encyclopedia import stable_name_key
        archive["manualEditorialAdmissions"] = {
            "schema":"grossesondes.music.manual-editorial-admissions.v1",
            "admissions":{stable_name_key("Existing"):{"name":"Existing",
                "reviewedAt":"2024-06-01","sources":["https://example.org/existing"]}}}
        ranks=planner.historical_review_ranks(archive,DAY)
        self.assertEqual(ranks[stable_name_key("Big Old")], ranks[stable_name_key("Shared")])
        self.assertLess(ranks[stable_name_key("Big Old")],ranks[stable_name_key("Small Recent")])
        self.assertNotIn(stable_name_key("Existing"),ranks)
        ss=single.empty();ss["revoked"]=["wikidata:Q6"]
        rows=[entry("Small Recent","Q1"),entry("Big Old","Q2"),entry("Existing","Q3"),
              entry("Future","Q4"),entry("Concert Band","Q5"),entry("Revoked","Q6"),
              entry("Ambiguous","Q7"),entry("Shared","Q8")]
        report=run([lead("Concert Band")],rows,ss=ss,
                   festivals=festival_catalogue("Future"),archive=archive)
        self.assertEqual([x["artistNameHint"] for x in report["candidates"]],
                         ["Concert Band","Future","Shared","Big Old","Small Recent","Existing"])
        self.assertFalse(report["admissionAllowed"])
        self.assertFalse(report["networkQualificationAllowed"])
        self.assertFalse(report["eventPublicationAllowed"])
        # A future blocker still wins even when its historical backlog rank
        # is lower, and the same limit applies.
        report=run([lead("Small Recent")],rows,ss=ss,archive=archive,limit=1)
        self.assertEqual([x["artistNameHint"] for x in report["candidates"]],["Small Recent"])

    def test_generic_concert_label_never_counts_as_blocker(self):
        rows=[entry("Historical","Q1"),entry("Future","Q2"),entry("Concert","Q3")]
        report=run([lead("Concert")],rows,festivals=festival_catalogue("Future"),
                   archive=historical_catalogue("Historical"))
        self.assertEqual([x["artistNameHint"] for x in report["candidates"]],
                         ["Future","Historical"])

    def test_archive_collision_revocation_and_missing_genre_are_held(self):
        ss=single.empty()
        ss["revoked"]=["wikidata:Q2"]
        rows=[entry("Band","Q1"),entry("Revoked","Q2"),entry("No Genre","Q3",genres=()),
              entry("Linked","Q4",[MB]),entry("Future","Q5")]
        archive=historical_catalogue("Band","Bänd","Revoked","No Genre","Linked")
        archive["knownFestivals"].append(dict(archive["knownFestivals"][0],slug="future",
                           startDate="2027-01-01",endDate="2027-01-02",lineup=["Future"]))
        report=run([],rows,ss=ss,archive=archive)
        self.assertEqual([(x["artistNameHint"],x["route"]) for x in report["candidates"]],
                         [("Linked","reciprocal")])


class HistoricalMusicSupplementTests(unittest.TestCase):
    def supplement(self):
        return {"schema":"grossesondes.music.historical-editions.v1",
                "publicationAllowed":False,"approvalsProposed":0,"editions":[{
                    "slug":"hellfest","startDate":"2024-06-27","endDate":"2024-06-30",
                    "source":"https://example.org/programme-2024",
                    "corroboratingSource":"https://example.net/programme-2024",
                    "lineup":["Historical Band"],"coverage":"partial",
                    "performanceVerified":False}]}

    def test_supplement_is_review_only_and_preserves_base(self):
        base=historical_catalogue("Baseline Band")
        extra=self.supplement()
        before=copy.deepcopy((base,extra))
        merged=planner.merge_archives(base,extra)
        self.assertEqual(len(merged["knownFestivals"]),2)
        report=run([], [entry("Historical Band","Q1"),entry("Baseline Band","Q2")],
                   archive=merged)
        self.assertEqual(report["eligibleCandidates"],2)
        self.assertTrue(all(x["historicalNomination"] and x["distinctBlockedDates"]==0
                            for x in report["candidates"]))
        self.assertFalse(report["admissionAllowed"])
        self.assertFalse(report["eventPublicationAllowed"])
        self.assertEqual((base,extra),before)

    def test_missing_supplement_preserves_legacy_bytes(self):
        base=historical_catalogue("Baseline Band")
        self.assertEqual(planner.merge_archives(base,None),base)
        self.assertIsNone(planner.merge_archives(None,None))
        with self.assertRaises(ValueError):
            planner.merge_archives(None,self.supplement())

    def test_duplicates_and_authority_are_refused(self):
        base=historical_catalogue("Baseline Band")
        for field,value in (("performanceVerified",True),("coverage","unknown"),
                            ("corroboratingSource","https://example.org/programme-2024"),
                            ("lineup",["Band","BAND"]),("startDate","2024-07-01")):
            extra=self.supplement()
            extra["editions"][0][field]=value
            with self.assertRaises(ValueError):
                planner.merge_archives(base,extra)
        extra=self.supplement()
        extra["editions"].append(dict(extra["editions"][0]))
        with self.assertRaises(ValueError):
            planner.merge_archives(base,extra)
        extra=self.supplement()
        extra["publicationAllowed"]=True
        with self.assertRaises(ValueError):
            planner.merge_archives(base,extra)

    def test_future_supplement_never_creates_a_nomination(self):
        extra=self.supplement()
        extra["editions"][0].update(startDate="2027-06-17",endDate="2027-06-20")
        merged=planner.merge_archives(historical_catalogue(),extra)
        self.assertEqual(run([], [entry("Historical Band","Q1")],
                            archive=merged)["candidates"],[])

    def test_committed_hellfest_seed_is_partial_and_dated(self):
        import json
        from pathlib import Path
        from scripts import music_publisher_registry_git as storage
        root=Path(__file__).resolve().parents[1]
        base=json.loads((root/storage.FESTIVAL_HISTORY_PATH).read_text(encoding="utf-8"))
        extra=json.loads((root/storage.MUSIC_HISTORY_PATH).read_text(encoding="utf-8"))
        merged=planner.merge_archives(base,extra)
        hellfest = [r for r in extra["editions"] if r["slug"] == "hellfest"]
        bloodstock = [r for r in extra["editions"] if r["slug"] == "bloodstock-open-air"]
        # Verify exact preservation and inclusion, not a stale edition count.\n        self.assertEqual(merged["knownFestivals"], base["knownFestivals"] + extra["editions"])
        self.assertEqual({r["startDate"][:4] for r in hellfest},
                         {"2006","2007","2008","2009","2023","2024","2025"})
        self.assertTrue(all(r["coverage"]=="partial" and r["performanceVerified"] is False
                            for r in extra["editions"]))
        self.assertEqual(sum(len(r["lineup"]) for r in hellfest),98)
        self.assertEqual(len({planner.name_key(n) for r in hellfest for n in r["lineup"]}),96)
        self.assertEqual({r["startDate"]: r["endDate"] for r in bloodstock}, {
            "2014-08-07":"2014-08-10", "2019-08-08":"2019-08-11",
            "2022-08-11":"2022-08-14", "2023-08-10":"2023-08-13",
            "2024-08-08":"2024-08-11", "2015-08-06":"2015-08-09",
            "2017-08-10":"2017-08-13", "2018-08-09":"2018-08-12",
            "2021-08-11":"2021-08-15", "2025-08-07":"2025-08-10",
            "2010-08-12":"2010-08-15", "2011-08-11":"2011-08-14",
            "2012-08-09":"2012-08-12", "2013-08-08":"2013-08-11",
            "2016-08-11":"2016-08-14", "2026-08-06":"2026-08-09"})
        self.assertEqual(sum(len(r["lineup"]) for r in bloodstock),1139)
        self.assertEqual(len({planner.name_key(n) for r in bloodstock for n in r["lineup"]}),881)
        self.assertTrue(all(r["source"].startswith("https://bloodstock.uk.com/")
                            and r["corroboratingSource"].startswith("https://www.setlist.fm/")
                            for r in bloodstock))
        # Historical label only; no admission, no synthetic future date.
        report = run([], [entry("Lethal Evil", "Q12345")], archive=merged)
        row = report["candidates"][0]
        self.assertTrue(row["historicalNomination"])
        self.assertEqual(row["latestHistoricalDate"], "2024-08-11")
        self.assertEqual(row["distinctBlockedDates"], 0)
        self.assertFalse(report["admissionAllowed"])
        self.assertFalse(report["eventPublicationAllowed"])
        self.assertEqual(run([], [entry("Lethal Evil", "Q12345", genres=())],
                             archive=merged)["candidates"], [])
        newer = run([], [entry("Mantis Defeats Jaguar", "Q12346")], archive=merged)
        self.assertEqual(newer["candidates"][0]["latestHistoricalDate"], "2026-08-09")
        self.assertEqual(newer["candidates"][0]["distinctBlockedDates"], 0)
        self.assertFalse(newer["admissionAllowed"])
        self.assertFalse(newer["eventPublicationAllowed"])
        restored = run([], [entry("Jukebox Monkey", "Q12347")], archive=merged)
        self.assertEqual(restored["candidates"][0]["latestHistoricalDate"], "2016-08-14")
        self.assertEqual(restored["candidates"][0]["distinctBlockedDates"], 0)
        self.assertFalse(restored["admissionAllowed"])
        self.assertFalse(restored["eventPublicationAllowed"])

    def test_committed_archive_reads_both_inputs_at_same_pinned_ref(self):
        from unittest.mock import patch, call
        from scripts import music_publisher_registry_git as storage
        base=historical_catalogue("Baseline Band")
        extra=self.supplement()
        with patch.object(storage,"blob_at",side_effect=["base-blob","extra-blob", None, None, None, None, None, None, None, None,None,None,None, None, None]) as blob, \
             patch.object(storage,"read_blob",side_effect=[base,extra]) as read:
            merged=planner.committed_archive("repo","pinned-main")
        self.assertEqual(blob.call_args_list,[
            call("repo","pinned-main",storage.FESTIVAL_HISTORY_PATH),
            call("repo","pinned-main",storage.MUSIC_HISTORY_PATH),
            call("repo", "pinned-main", storage.WACKEN_HISTORICAL_RESEARCH_PATH),
            call("repo", "pinned-main", storage.GRASPOP_HISTORICAL_RESEARCH_PATH),
            call("repo", "pinned-main", storage.SUMMER_BREEZE_HISTORICAL_RESEARCH_PATH),
            call("repo", "pinned-main", storage.BRUTAL_ASSAULT_HISTORICAL_RESEARCH_PATH),
            call("repo", "pinned-main", storage.MARYLAND_DEATHFEST_HISTORICAL_RESEARCH_PATH),
            call("repo", "pinned-main", storage.OBSCENE_EXTREME_HISTORICAL_RESEARCH_PATH),
            call("repo", "pinned-main", storage.PARTY_SAN_HISTORICAL_RESEARCH_PATH),
            call("repo", "pinned-main", storage.MANUAL_EDITORIAL_ADMISSIONS_PATH),
            call("repo","pinned-main",storage.LICENSED_HELLFEST_PATH),
            call("repo","pinned-main",storage.LICENSED_HELLFEST_2010S_PATH),
            call("repo","pinned-main",storage.LICENSED_HELLFEST_2020S_PATH),
            call("repo", "pinned-main", storage.LICENSED_MOTOCULTOR_PATH),
            call("repo", "pinned-main", storage.LICENSED_MOTOCULTOR_ANNUAL_PATH)])
        self.assertEqual(read.call_args_list,[call("repo","base-blob"),call("repo","extra-blob")])
        self.assertEqual(merged,planner.merge_archives(base,extra))

class BookingTargetedAdmissionPlanTests(unittest.TestCase):
    def test_exact_fresh_roster_only_after_existing_priorities(self):
        rows = [entry("A Booking", "Q1"), entry("Z History", "Q2"),
                entry("Z Festival", "Q3"), entry("Z Concert", "Q4")]
        result = run([lead("Z Concert")], rows,
                     festivals=festival_catalogue("Z Festival"),
                     archive=historical_catalogue("Z History"), booking_names=["A Booking"])
        self.assertEqual([r["artistNameHint"] for r in result["candidates"]],
                         ["Z Concert", "Z Festival", "Z History", "A Booking"])
        candidate = result["candidates"][-1]
        self.assertTrue(candidate["bookingNomination"])
        self.assertEqual(candidate["distinctBlockedDates"], 0)
        self.assertFalse(result["admissionAllowed"])
        self.assertFalse(result["eventPublicationAllowed"])

    def test_roster_cannot_override_stale_missing_genre_revocation_or_collision(self):
        ss = single.empty()
        ss["revoked"] = ["wikidata:Q4"]
        rows = [entry("Stale", "Q1", checkedAt="2026-10-01"),
                entry("No Genre", "Q2", genres=()), entry("Collision", "Q3"),
                entry("Revoked", "Q4"), entry("Exact", "Q5"),
                entry("Reciprocal", "Q6", links=[MB], genres=())]
        names = ["Stale", "No Genre", "Collision", "Collisión", "Revoked",
                 "Éxact", "Reciprocal"]
        result = run([], rows, ss=ss, booking_names=names)
        self.assertEqual([r["artistNameHint"] for r in result["candidates"]], ["Reciprocal"])
        self.assertEqual(result["candidates"][0]["route"], "reciprocal")

    def test_wacken_keeps_independent_source_and_withholds_cross_source_collisions(self):
        rows = [entry("Shared","Q1"),entry("Accent","Q2"),entry("Wacken","Q3"),
                entry("Agency","Q4"),entry("Event","Q5")]
        result = run([lead("Event")],rows,booking_names=["Shared","Accént","Agency"],
                     wacken_names=["Shared","Accent","Wacken"])
        candidates = result["candidates"]
        self.assertEqual(candidates[0]["artistNameHint"],"Event")
        by_name = {r["artistNameHint"]:r for r in candidates}
        self.assertNotIn("Accent",by_name)
        self.assertTrue(by_name["Shared"]["bookingNomination"])
        self.assertTrue(by_name["Shared"]["wackenNomination"])
        self.assertTrue(by_name["Agency"]["bookingNomination"])
        self.assertNotIn("wackenNomination",by_name["Agency"])
        self.assertTrue(by_name["Wacken"]["wackenNomination"])
        self.assertNotIn("bookingNomination",by_name["Wacken"])
        self.assertFalse(result["admissionAllowed"])

    def test_summer_breeze_distinct_source_and_shared_collision(self):
        rows = [entry("Shared","Q1"),entry("Accent","Q2"),entry("Summer","Q3"),
                entry("Agency","Q4"),entry("Event","Q5")]
        result = run([lead("Event")],rows,booking_names=["Shared","Accént","Agency"],
                     wacken_names=["Shared"],summer_breeze_names=["Shared","Accent","Summer"])
        candidates = result["candidates"]
        self.assertEqual(candidates[0]["artistNameHint"],"Event")
        by_name = {r["artistNameHint"]:r for r in candidates}
        self.assertNotIn("Accent",by_name)
        for k in ("bookingNomination","wackenNomination","summerBreezeNomination"):
            self.assertTrue(by_name["Shared"][k])
        self.assertTrue(by_name["Summer"]["summerBreezeNomination"])
        self.assertNotIn("bookingNomination",by_name["Summer"])
        self.assertFalse(result["admissionAllowed"])
