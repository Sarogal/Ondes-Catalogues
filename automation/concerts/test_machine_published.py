"""Machine first-party published monitoring and private URL recovery."""
import copy
import datetime as dt
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import machine_moulin_rouge_review as machine
from test_machine_moulin_rouge_review import card, detail, index, SOURCE

TODAY = dt.date(2026, 12, 18)
URL = "https://www.lamachinedumoulinrouge.com/evenement/the-ocean/"
OLD_URL = "https://billetterie.seetickets.fr/index-css5-garmonbozia-pg1.html"
VENUE = {"id": machine.VENUE_ID, "name": SOURCE["name"], "city": "Paris", "department": "75"}
ARTISTS = [{"id": "the-ocean", "name": "The Ocean", "aliases": []},
           {"id": "a-a-williams", "name": "A.A. Williams", "aliases": []}]
EVENT = {"id": "go-c-20270129-paris-the-ocean", "title": "The Ocean",
         "date": "2027-01-29", "venueId": machine.VENUE_ID,
         "status": "confirmed", "sourceType": "organisateur",
         "officialUrl": URL, "artistIds": ["the-ocean"], "genres": ["Post-metal"]}
PAGE = detail("THE OCEAN + A.A. WILLIAMS", ("THE OCEAN", "A.A. WILLIAMS")).replace(
    "2027-01-24", "2027-01-29").replace("Dim 24/01", "Ven 29/01")


def catalogue(events=None):
    return {"schemaVersion": 1, "venues": [copy.deepcopy(VENUE)],
            "artists": copy.deepcopy(ARTISTS), "events": copy.deepcopy(events or [EVENT])}


def discovery(*rows):
    return {"schema": "grossesondes.concert.discovery.v1",
            "generatedAt": "2026-12-18T10:00:00+00:00",
            "publicationAllowed": False, "automaticPublication": False,
            "candidates": list(rows)}


def discovered(url=URL, title="THE OCEAN + A.A. WILLIAMS"):
    html = index(card(url, title=title)).replace(
        "2027-01-24", "2027-01-29").replace("Dim 24/01", "Ven 29/01")
    return machine.index_candidates(html, machine.AGENDA, SOURCE, TODAY)[0]


class MachinePublishedTests(unittest.TestCase):
    def test_exact_published_detail_and_venue_scope(self):
        self.assertEqual(machine.published_detail(PAGE, EVENT)["visibleBillNames"],
                         ["THE OCEAN", "A.A. WILLIAMS"])
        for event in (dict(EVENT, officialUrl=OLD_URL),
                      dict(EVENT, officialUrl=URL + "?x=1"),
                      dict(EVENT, officialUrl=URL.replace("www.", "evil.")),
                      dict(EVENT, venueId="another-venue")):
            self.assertIsNone(machine.published_detail(PAGE, event))
        self.assertFalse(machine.published_venue_matches(dict(VENUE, city="Lyon")))

    def test_published_watch_detects_addition_without_status_mutation(self):
        import published_watch as watch
        lookup = {a["id"]: a["name"] for a in ARTISTS}
        self.assertEqual(watch.source_kind(EVENT), "machine")
        self.assertEqual(watch.inspect(EVENT, PAGE, lookup)["status"], "lineup_review")
        full = dict(EVENT, artistIds=["the-ocean", "a-a-williams"])
        self.assertEqual(watch.inspect(full, PAGE, lookup)["status"], "matched")
        moved = PAGE.replace("2027-01-29", "2027-01-30").replace("Ven 29/01", "Sam 30/01")
        self.assertEqual(watch.inspect(EVENT, moved, lookup)["status"], "date_review")
        self.assertEqual(watch.inspect(EVENT, "<article>Unavailable</article>", lookup)["status"],
                         "unverifiable")
        self.assertIsNone(watch.source_kind(dict(EVENT, officialUrl=OLD_URL)))

    def test_audit_and_fresh_publisher_use_same_bound_url_existing_artist(self):
        import published_lineup_audit as audit
        from automation.concerts import published_lineup_patch_builder as builder
        from scripts import concert_published_lineup_contract as contract
        cat = catalogue()
        prior = copy.deepcopy(cat)
        report = audit.build(cat, TODAY, slot=2, fetch=lambda u, c: PAGE)
        self.assertEqual(report["checks"][0]["missingNamedArtists"], ["A.A. WILLIAMS"])
        proposals = builder.build(cat, report, TODAY, fetch=lambda u, c: PAGE)["proposals"]
        self.assertEqual(len(proposals), 1)
        proposal = proposals[0]
        self.assertEqual(proposal["artistIds"], ["the-ocean", "a-a-williams"])
        self.assertEqual(proposal["newArtists"], [])
        original = {"reviewDecision": "approved", "event": EVENT}
        applied, changed, added = contract.apply(proposal, original, cat, TODAY, fetch=lambda u: PAGE)
        self.assertTrue(changed)
        self.assertEqual(added, 0)
        self.assertEqual(applied["events"][0]["officialUrl"], URL)
        self.assertEqual(applied["events"][0]["artistIds"], proposal["artistIds"])
        self.assertEqual(cat, prior)
        # Re-read failure or changed plate must refuse even a prebuilt correction.
        with self.assertRaises(ValueError):
            contract.apply(proposal, original, cat, TODAY,
                           fetch=lambda u: PAGE.replace("<span>A.A. WILLIAMS</span>", "<span>OTHER</span>"))
        with self.assertRaises(ValueError):
            audit.bill_from_page(PAGE, EVENT, dict(VENUE, city="Lyon"),
                                 {a["id"]: a for a in ARTISTS})

    def test_recovery_is_same_day_exact_bill_unique_and_never_approved(self):
        legacy = dict(EVENT, officialUrl=OLD_URL, sourceType="billetterie")
        cat = catalogue([legacy])
        row = discovered()
        hints = machine.source_recovery_hints(cat, discovery(row), TODAY)
        self.assertEqual(len(hints), 1)
        self.assertEqual(hints[0]["candidateOfficialUrl"], URL)
        self.assertFalse(hints[0]["publicationAllowed"])
        self.assertFalse(hints[0]["correctionAuthorized"])
        self.assertFalse(hints[0]["detailPreviouslyCorroborated"])
        self.assertEqual(cat["events"][0]["officialUrl"], OLD_URL)
        # No guessing if a second page fits or a source/date/artist disagrees.
        second = discovered(URL.replace("the-ocean", "another-show"))
        for report in (discovery(row, second),
                       discovery(discovered(title="A.A. WILLIAMS")),
                       discovery(dict(row, visibleBillConflict=True)),
                       discovery(dict(row, publicationAllowed=True)),
                       discovery(dict(row, city="Lyon")),
                       discovery(dict(row, date="2027-01-30")),
                       dict(discovery(row), generatedAt="2026-12-17T10:00:00+00:00")):
            self.assertEqual(machine.source_recovery_hints(cat, report, TODAY), [])
        self.assertEqual(machine.source_recovery_hints(catalogue([legacy, EVENT]),
                                                       discovery(row), TODAY), [])

    def test_recovery_is_separate_from_correctable_lineup_checks(self):
        import published_lineup_audit as audit
        from automation.concerts import published_lineup_patch_builder as builder
        legacy = dict(EVENT, officialUrl=OLD_URL, sourceType="billetterie")
        cat = catalogue([legacy])
        calls = []
        def fetch(url, cache):
            calls.append(url)
            raise ValueError("generic ticket listing")
        report = audit.build(cat, TODAY, slot=2, fetch=fetch, discovery=discovery(discovered()))
        self.assertEqual(calls, [URL])
        self.assertEqual(len(report["sourceRecoveryHints"]), 1)
        self.assertEqual(report["checks"], [])
        self.assertEqual(report["sourceRecoveryEvidence"][0]["state"], "held_unverifiable_recovered_source")
        self.assertEqual(builder.build(cat, report, TODAY, fetch=fetch)["proposals"], [])
        self.assertEqual(calls, [URL])

    def test_fresh_recovery_binds_original_bill_without_authority(self):
        import published_lineup_audit as audit
        from automation.concerts import published_lineup_patch_builder as builder
        legacy = dict(EVENT, officialUrl=OLD_URL, sourceType="billetterie")
        cat = catalogue([legacy])
        prior = copy.deepcopy(cat)
        calls = []
        def fetch(url, cache):
            calls.append(url)
            return PAGE
        report = audit.build(cat, TODAY, slot=2, limit=1, fetch=fetch,
                             discovery=discovery(discovered()))
        self.assertEqual(calls, [URL])
        evidence = report["sourceRecoveryEvidence"][0]
        self.assertEqual(evidence["state"], "recovered_source_corroborated_review_only")
        self.assertEqual(evidence["originalArtistIds"], ["the-ocean"])
        self.assertEqual(evidence["officialNamedArtists"], ["THE OCEAN", "A.A. WILLIAMS"])
        self.assertTrue(evidence["detailRechecked"])
        self.assertTrue(evidence["originalApprovalRequired"])
        self.assertFalse(evidence["correctionAuthorized"])
        self.assertFalse(evidence["publicationAllowed"])
        self.assertEqual(evidence["oldOfficialUrl"], OLD_URL)
        self.assertEqual(evidence["candidateOfficialUrl"], URL)
        self.assertEqual(report["checks"], [])
        self.assertEqual(builder.build(cat, report, TODAY, fetch=fetch)["proposals"], [])
        self.assertEqual(calls, [URL])
        self.assertEqual(cat, prior)

    def test_recovery_rejects_changed_date_venue_or_original_bill(self):
        import published_lineup_audit as audit
        legacy = dict(EVENT, officialUrl=OLD_URL, sourceType="billetterie")
        cat = catalogue([legacy])
        for page in (
                PAGE.replace("2027-01-29", "2027-01-30").replace("Ven 29/01", "Sam 30/01"),
                PAGE.replace("<span>Central</span>", "<span>Other</span>"),
                PAGE.replace("THE OCEAN", "OTHER BAND"),
                PAGE.replace("<span>A.A. WILLIAMS</span>", "<span>OTHER</span>")):
            with self.subTest(page=page[:90]):
                report = audit.build(cat, TODAY, slot=2, limit=1,
                                     fetch=lambda u, c: page,
                                     discovery=discovery(discovered()))
                evidence = report["sourceRecoveryEvidence"][0]
                self.assertEqual(evidence["state"], "held_unverifiable_recovered_source")
                self.assertFalse(evidence["detailRechecked"])

    def test_recovery_never_reuses_url_attached_to_another_venue(self):
        legacy = dict(EVENT, officialUrl=OLD_URL, sourceType="billetterie")
        other = dict(EVENT, id="other-event", venueId="other-venue")
        cat = catalogue([legacy, other])
        self.assertEqual(machine.source_recovery_hints(cat, discovery(discovered()), TODAY), [])

    def test_recovery_respects_budget_beyond_normal_selection(self):
        import published_lineup_audit as audit
        legacy = dict(EVENT, officialUrl=OLD_URL, sourceType="billetterie")
        normal_events = [
            dict(EVENT, id="other-" + str(i), date=f"2027-02-{i:02d}",
                 officialUrl=f"https://example.org/event/{i}", venueId="other")
            for i in range(1, 21)]
        cat = catalogue([legacy, *normal_events])
        # Multiple ordinary concerts fill the slot. The recovery uses at
        # most one bounded probe and cannot turn the recovered URL into a
        # regular lineup check.
        for slot in (0, 1, 2):
            calls = []
            def fetch(url, cache):
                calls.append(url)
                return PAGE
            report = audit.build(cat, TODAY, slot=slot, limit=2,
                                 fetch=fetch, discovery=discovery(discovered()))
            self.assertLessEqual(len(calls), 2)
            self.assertEqual(report["sourceRecoveryProbes"], 1)
            self.assertIn(URL, calls)
            self.assertNotIn(URL, [c["officialUrl"] for c in report["checks"]])
            self.assertEqual(report["examinedConcerts"] + report["sourceRecoveryProbes"], len(calls))

    def test_multiple_legacy_sources_rotate_across_slots(self):
        import published_lineup_audit as audit
        url2 = URL.replace("the-ocean", "beta")
        legacy = dict(EVENT, officialUrl=OLD_URL, sourceType="billetterie")
        second = dict(legacy, id="second-event", date="2027-01-30",
                      artistIds=["beta"], title="Beta")
        cat = catalogue([legacy, second])
        cat["artists"].append({"id": "beta", "name": "Beta", "aliases": []})
        second_index = index(card(url2, title="BETA")).replace(
            "2027-01-24", "2027-01-30").replace("Dim 24/01", "Sam 30/01")
        second_row = machine.index_candidates(second_index, machine.AGENDA, SOURCE, TODAY)[0]
        second_page = detail("BETA", ("BETA",)).replace(
            "2027-01-24", "2027-01-30").replace("Dim 24/01", "Sam 30/01")
        found = set()
        for slot in (0, 1, 2):
            report = audit.build(cat, TODAY, slot=slot, limit=2,
                                 fetch=lambda u, c: second_page if u == url2 else PAGE,
                                 discovery=discovery(discovered(), second_row))
            self.assertEqual(len(report["sourceRecoveryEvidence"]), 1)
            evidence = report["sourceRecoveryEvidence"][0]
            self.assertTrue(evidence["detailRechecked"])
            found.add(evidence["candidateOfficialUrl"])
        self.assertEqual(found, {URL, url2})

if __name__ == "__main__":
    unittest.main()
