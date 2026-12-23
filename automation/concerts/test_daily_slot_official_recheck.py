"""Three daily independent recheck cohorts, without weakening approvals.

No private registry or network data is required; the public source manifest,
actual publisher validation and stability rules remain unmodified.
"""
import copy
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import official_recheck

TODAY = dt.date(2026, 11, 20)
CATALOGUE = {
    "schemaVersion": 1, "mode": "preview-public-unlisted",
    "venues": [], "artists": [], "events": [],
}
APPROVALS = {"schema": "grossesondes.concert.approvals.v1",
             "approvals": [], "venueApprovals": []}


def indexed_row(i):
    return {
        "status": "pending_review", "stableObservations": 2,
        "candidate": {
            "candidateId": f"synthetic-site-{i:03d}",
            "source": "agenda_officiel_structuré",
            "reviewBucket": "genre_unknown",
            "sourceUrl": f"https://larayonne.org/evenement/synthetic-show-{i:03d}/",
            "date": "2027-05-17", "venue": "La Rayonne",
            "city": "Villeurbanne", "department": "69",
            "publicationAllowed": False,
            "reviewRequired": True,
        },
    }


class MultiSlotRecheckTests(unittest.TestCase):
    def process(self, entries, slot, **kw):
        fake_fetch = kw.pop("fetch", lambda *_: "<html>No official proof</html>")
        return official_recheck.process(
            {"items": entries}, CATALOGUE, APPROVALS, TODAY,
            fetch=fake_fetch, scan_slot=slot, **kw)

    def test_three_daily_cycles_recheck_distinct_stable_cohorts(self):
        registry = {f"case-{i:03d}": indexed_row(i) for i in range(36)}
        before = copy.deepcopy(registry)
        selections = []
        for slot in (0, 1, 2):
            out, report = self.process(registry, slot)
            self.assertEqual(out, APPROVALS)
            self.assertEqual(report["scanSlot"], slot)
            self.assertEqual(report["totalEligible"], 36)
            self.assertEqual(report["evaluated"], 12)
            self.assertEqual(report["newApprovals"], [])
            selections.append({x["candidateId"] for x in report["results"]})
        self.assertTrue(all(len(s) == 12 for s in selections))
        self.assertFalse(selections[0] & selections[1])
        self.assertFalse(selections[0] & selections[2])
        self.assertFalse(selections[1] & selections[2])
        _, repeat = self.process(registry, 1)
        self.assertEqual(
            selections[1], {x["candidateId"] for x in repeat["results"]})
        self.assertEqual(registry, before)

    def test_unreviewed_sources_are_preserved_but_never_exhaust_review_slots(self):
        # A source listing from an unknown/unreviewed venue is NOT publisher
        # authority. Hundreds of these must not starve already-reviewed
        # sources. There is no venue-specific admission exception here.
        entries = {f"unreviewed-{i:03d}": {
            "status": "pending_review", "stableObservations": 2,
            "candidate": {
                "candidateId": f"unreviewed-{i:03d}",
                "source": "agenda_officiel_structuré",
                "reviewBucket": "genre_unknown",
                "sourceUrl": f"https://unknown.example/event/{i:03d}/",
                "date": "2027-05-17", "venue": "A newly discovered venue",
                "city": "Paris", "department": "75",
                "publicationAllowed": False, "reviewRequired": True,
            },
        } for i in range(100)}
        entries.update({f"trusted-{i:03d}": indexed_row(i)
                        for i in range(17)})
        before = copy.deepcopy(entries)
        attempted = []
        def fetch(url, *_):
            attempted.append(url)
            self.assertTrue(url.startswith("https://larayonne.org/evenement/"))
            return "<html>Missing independent official Event proof</html>"
        daily = []
        for slot in (0, 1, 2):
            _, report = self.process(entries, slot, fetch=fetch)
            self.assertEqual(report["awaitingIndependentSourceAdmission"], 100)
            self.assertEqual(report["totalEligible"], 17)
            self.assertEqual(report["newApprovals"], [])
            self.assertEqual(report["newSiteApprovals"], [])
            daily.extend(x["candidateId"] for x in report["results"])
        self.assertEqual(len(set(daily)), 17)
        self.assertEqual(set(daily), {
            f"synthetic-site-{i:03d}" for i in range(17)})
        self.assertEqual(len(attempted), 17)
        self.assertEqual(entries, before)

    def test_all_unreviewed_sources_deferred_without_network(self):
        entries = {f"unreviewed-{i}": {
            "status": "pending_review", "stableObservations": 2,
            "candidate": {
                "candidateId": f"unreviewed-{i}",
                "source": "agenda_officiel_structuré",
                "reviewBucket": "genre_tag_review",
                "date": "2027-05-17",
                "sourceUrl": f"https://unknown.example/band-{i}/",
                "venue": "Unknown", "city": "Paris", "department": "75",
                "publicationAllowed": False, "reviewRequired": True,
            },
        } for i in range(12)}
        for slot in (0, 1, 2):
            result, report = self.process(entries, slot,
                fetch=lambda *_: self.fail("Unreviewed source fetched"))
            self.assertEqual(result, APPROVALS)
            self.assertEqual(report["totalEligible"], 0)
            self.assertEqual(report["evaluated"], 0)
            self.assertEqual(report["awaitingIndependentSourceAdmission"], 12)
        self.assertEqual(len(entries), 12)

    def test_43_eligible_get_one_distinct_daily_recheck(self):
        # Actual 20 November queue had 43 potentially inspectable rows. An
        # uncapped daily sweep used to leave 13 rows unrechecked each day.
        entries = {f"case-{i:03d}": indexed_row(i) for i in range(43)}
        lists = []
        for slot in (0, 1, 2):
            _, report = self.process(entries, slot)
            lists.append({x["candidateId"] for x in report["results"]})
            self.assertEqual(report["dailyReviewCapacity"], 43)
            self.assertEqual(report["dailyReviewLimitPerSlot"], 16)
        self.assertEqual([len(x) for x in lists], [14, 14, 15])
        self.assertEqual(len(set.union(*lists)), 43)
        self.assertEqual(sum(map(len, lists)), 43)

    def test_larger_queues_rotate_without_daily_overlap(self):
        entries = [indexed_row(i) for i in range(100)]
        for day_offset in (0, 1, 2):
            daily = []
            for slot in (0, 1, 2):
                cohort = official_recheck.scheduled_review_cohort(
                    entries, TODAY + dt.timedelta(days=day_offset), slot, 16)
                daily.extend(row["candidate"]["candidateId"] for row in cohort)
            self.assertEqual(len(daily), 48)
            self.assertEqual(len(set(daily)), 48)
            if day_offset == 0:
                first_day = set(daily)
            elif day_offset == 1:
                second_day = set(daily)
                self.assertTrue(first_day.isdisjoint(second_day))
            else:
                self.assertEqual(len(first_day | second_day | set(daily)), 100)

    def test_small_queue_not_starved_on_any_slot(self):
        entries = [indexed_row(1)]
        for slot in (0, 1, 2):
            selected = official_recheck.scheduled_review_cohort(
                entries, TODAY, slot, 16)
            self.assertEqual(selected, entries)

    def test_trusted_push_full_bounded_cohort_preserves_independent_checks(self):
        # A trusted push can recheck today's 22 eligible leads in one run,
        # without creating any event approval from discovery metadata alone.
        rows = {f"case-{i:03d}": indexed_row(i) for i in range(22)}
        before = copy.deepcopy(rows)
        for slot in (0, 1, 2):
            proposed, report = self.process(rows, slot, limit=24)
            self.assertEqual(report["totalEligible"], 22)
            self.assertEqual(report["dailyReviewCapacity"], 22)
            self.assertEqual(report["dailyReviewLimitPerSlot"], 24)
            self.assertEqual(report["evaluated"], 22)
            self.assertEqual(report["newApprovals"], [])
            self.assertEqual(report["newSiteApprovals"], [])
            self.assertEqual(proposed, APPROVALS)
        self.assertEqual(rows, before)

    def test_late_new_official_lead_uses_only_spare_last_slot_capacity(self):
        # A first-party concert found in the evening may belong to the first
        # daily cohort. A spare slot must independently review it the SAME day,
        # even when it was discovered after that cohort ran. No special artist
        # or URL is authorized, and the original last-slot rows remain covered.
        entries = [indexed_row(i) for i in range(21)]
        fresh = entries[4]
        fresh["stableObservations"] = 1
        fresh["candidate"]["source"] = "agenda_officiel_visible_bill"
        fresh["candidate"]["reviewBucket"] = "genre_tag_review"
        fresh["firstSeenAt"] = TODAY.isoformat() + "T19:32:42+00:00"
        before = copy.deepcopy(entries)

        chosen = official_recheck.scheduled_review_cohort(
            entries, TODAY, scan_slot=2, limit=16)
        ids = [row["candidate"]["candidateId"] for row in chosen]
        self.assertEqual(len(ids), 8)  # 7 normal + 1 unused-budget probe
        self.assertEqual(len(set(ids)), len(ids))
        self.assertIn("synthetic-site-004", ids)
        self.assertEqual(set(ids[:7]), {
            f"synthetic-site-{i:03d}" for i in range(14, 21)})
        self.assertEqual(entries, before)

        registry = {row["candidate"]["candidateId"]: row for row in entries}
        proposed, report = self.process(registry, 2)
        self.assertEqual(report["evaluated"], 8)
        self.assertIn("synthetic-site-004",
                      {row["candidateId"] for row in report["results"]})
        # Scheduling never signs a show from an incomplete fake official page.
        self.assertEqual(report["newApprovals"], [])
        self.assertEqual(proposed, APPROVALS)
        self.assertEqual(entries, before)

    def test_spare_review_slots_do_not_recheck_stale_or_malformed_leads(self):
        entries = [indexed_row(i) for i in range(21)]
        fresh = entries[4]
        for when in ("2026-11-19T19:32:42+00:00", "not-a-timestamp",
                     "2026-11-20T19:32:42"):
            with self.subTest(when=when):
                fresh["firstSeenAt"] = when
                rows = official_recheck.scheduled_review_cohort(
                    entries, TODAY, scan_slot=2, limit=16)
                self.assertEqual([x["candidate"]["candidateId"]
                                  for x in rows], [
                    f"synthetic-site-{i:03d}" for i in range(14, 21)])

    def test_oversubscribed_cohort_never_exceeds_existing_review_limit(self):
        entries = [indexed_row(i) for i in range(100)]
        for row in entries:
            row["firstSeenAt"] = TODAY.isoformat() + "T12:00:00+00:00"
        slots = [official_recheck.scheduled_review_cohort(
            entries, TODAY, slot, 16) for slot in (0, 1, 2)]
        self.assertEqual([len(slot) for slot in slots], [16, 16, 16])
        ids = [r["candidate"]["candidateId"]
               for slot in slots for r in slot]
        self.assertEqual(len(set(ids)), 48)

    def test_capacity_and_slot_cannot_be_unbounded(self):
        for bad in (-1, 0, 41, True, "16"):
            with self.subTest(limit=bad), self.assertRaises(ValueError):
                official_recheck.scheduled_review_cohort([], TODAY, 1, bad)


    def test_listing_without_individual_event_never_spends_review_budget(self):
        items = {f"case-{i}": indexed_row(i) for i in range(12)}
        for k, source in enumerate((
            "promoter_official_tour", "artist_official_tour",
            "promoter_official_tour_detail",
        )):
            items[f"missing-{k}"] = {
                "status": "pending_review", "stableObservations": 2,
                "candidate": {
                    "candidateId": f"missing-event-detail-{k}",
                    "date": "2027-05-17", "source": source,
                    "newVenueToReview": True,
                    "reviewBucket": "genre_unknown",
                    "publicationAllowed": False, "reviewRequired": True,
                }}
        out, report = self.process(items, 0)
        self.assertEqual(out, APPROVALS)
        self.assertEqual(report["awaitingIndividualOfficialEventDetail"], 3)
        self.assertEqual(report["totalEligible"], 12)
        self.assertEqual(report["evaluated"], 12)
        self.assertTrue(all(not x["candidateId"].startswith("missing-")
                            for x in report["results"]))
        self.assertEqual(len(items), 15)  # Still archived, never deleted.

    def test_one_day_and_rejected_rows_remain_quarantined(self):
        items = {
            "one": dict(indexed_row(1), stableObservations=1),
            "decided": dict(indexed_row(2), status="rejected"),
            "ready": indexed_row(3),
        }
        _, report = self.process(items, 2)
        self.assertEqual(report["evaluated"], 2)
        self.assertEqual(report["decidedSkipped"], 1)
        self.assertEqual(report["totalEligible"], 2)
        self.assertEqual(report["newApprovals"], [])

    def lineup(self, i, name, age):
        row = indexed_row(i)
        day = (TODAY - dt.timedelta(days=age)).isoformat()
        row.update(lastSeenAt=day + "T08:30:00+00:00", lastStableObservationDay=day)
        row["candidate"].update(
            source="agenda_officiel_ferrailleur_genre", reviewBucket="genre_tag_review",
            sourcePage="https://example.org/agenda", sourceUrl="https://example.org/show/1",
            officialDetailFound=True, possibleExistingConcert=False, localTime="20:00",
            name=name, leadArtist="Alpha")
        return row

    def test_recent_stable_extension_frees_slots_without_approving_or_deleting(self):
        items = {"new": self.lineup(3, "Alpha + Beta + Gamma", 0),
                 "first": self.lineup(1, "Alpha", 5),
                 "middle": self.lineup(2, "Alpha + Beta", 3)}
        before = copy.deepcopy(items)
        out, report = self.process(items, 0)
        self.assertEqual(items, before)
        self.assertEqual(out, APPROVALS)
        self.assertEqual(report["supersededLineupVersionsDeferred"], 2)
        self.assertEqual(report["evaluated"], 1)
        self.assertEqual(report["results"][0]["candidateId"],
                         items["new"]["candidate"]["candidateId"])
        items["new"]["status"] = "rejected"
        _, report = self.process(items, 0)
        self.assertEqual(report["evaluated"], 2)
        self.assertEqual(report["decidedSkipped"], 1)

    def test_independent_or_uncertain_bills_stay_in_rotation(self):
        old = self.lineup(1, "Alpha + Beta", 5)
        new = self.lineup(2, "Alpha + Beta + Gamma", 0)
        for changes in (dict(localTime="21:00"), dict(venue="Other"),
                        dict(date="2027-05-18"), dict(officialDetailFound=False),
                        dict(sourceUrl="https://example.org/show/2"),
                        dict(possibleExistingConcert=True), dict(name="Alpha + Gamma")):
            with self.subTest(changes=changes):
                rows = [old, dict(new, candidate=dict(new["candidate"], **changes))]
                self.assertEqual(official_recheck.current_lineups(rows, TODAY), rows)
        for variant in (dict(new, stableObservations=1), dict(new, lastSeenAt="bad"),
                        self.lineup(3, "Alpha + Beta + Gamma", 5),
                        self.lineup(3, "Alpha + Beta + Gamma", 3)):
            rows = [old, variant]
            self.assertEqual(official_recheck.current_lineups(rows, TODAY), rows)
        rows = [old, self.lineup(4, "Alpha + Delta", 4), new]
        self.assertEqual(official_recheck.current_lineups(rows, TODAY), rows)

    def test_invalid_slot_rejected_before_any_approval_or_network(self):
        for bad in (-1, 3, "1", True, None):
            with self.subTest(slot=bad), self.assertRaises(ValueError):
                self.process({"one": indexed_row(1)}, bad)


if __name__ == "__main__":
    unittest.main()
