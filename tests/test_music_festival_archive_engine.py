"""Offline fixtures for source-specific archive discovery, not admissions."""
import copy
import datetime as dt
import json
from pathlib import Path
import unittest

from scripts import music_festival_archive_engine as engine

DAY = dt.date(2026, 12, 30)
GRASPOP = engine.ADAPTERS["graspop-history"][0]
SUMMER = engine.ADAPTERS["summer-breeze-history"][0]
G1996 = GRASPOP + "/1996"
G2025 = GRASPOP + "/2025"
S2025 = SUMMER + "summer-breeze-2025-226361/"
CONFIG = {"schema": engine.CONFIG_SCHEMA, "festivals": [
    {"slug": "graspop-metal-meeting", "name": "Graspop Metal Meeting",
     "country": "Belgium", "adapter": "graspop-history"},
    {"slug": "summer-breeze", "name": "Summer Breeze",
     "country": "Germany", "adapter": "summer-breeze-history"},
    {"slug": "wacken-open-air", "name": "Wacken", "country": "Germany", "adapter": None},
]}
HISTORY = {"schema": 2, "knownFestivals": [
    {"slug": "small-fest", "name": "Small Fest",
     "officialSite": "https://unreviewed.example/", "lineup": ["Not accepted from here"]},
]}
PAGES = {
    GRASPOP: '<h1>History</h1><a href="/en/history/1996">1996</a>'
             '<a href="/en/history/2025">2025</a>'
             '<a href="https://evil.example/en/history/2024">2024</a>'
             '<a href="/en/history/2027">Future</a><a href="/en/history/2026?x=y">Query</a>',
    SUMMER: '<a href="/en/rueckblick/summer-breeze-2025-226361/">2025</a>'
            '<a href="/en/bilder/festival/summer-breeze-2009/">Gallery</a>',
    G1996: '<nav><ul><li>Tickets</li></ul></nav><h1>1996</h1>'
           '<h2>Played AT GMM in 1996</h2><ol><li>Iron Maiden</li>'
           '<li>Morbid Angel</li><li>Iron Maiden</li></ol><h2>Footer</h2><ul><li>Contact</li></ul>',
    G2025: '<h2>Played AT GMM in 2025</h2><ol><li>Flogging Molly</li>'
           '<li>DJ Example</li></ol>',
    S2025: '<h1>Summer Breeze 2025</h1><p>Dienstag 12.08.2025</p>'
           '<ul><li>Defiance HC</li><li>Space Chaser</li></ul>'
           '<h3>Mittwoch 13.08.2025</h3><ul><li>Space Chaser</li><li>Baest</li></ul>'
           '<h2>Navigation</h2><ul><li>Tickets</li></ul>',
}


class FestivalArchiveEngineTests(unittest.TestCase):
    def run_pass(self, state, day, calls, *, pages=PAGES, limit=6):
        def fetch(url):
            calls.append(url)
            return pages[url]
        return engine.cycle(CONFIG, HISTORY, state, today=day, fetch=fetch, limit=limit)

    def test_seed_registry_keeps_small_festivals_and_requires_source_review(self):
        rows = engine.registry(CONFIG, HISTORY)
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows["small-fest"]["status"], "needs_source_review")
        self.assertEqual(rows["wacken-open-air"]["status"], "needs_source_review")
        bad = copy.deepcopy(CONFIG)
        bad["festivals"][2]["adapter"] = "graspop-history"
        with self.assertRaises(ValueError):
            engine.registry(bad, HISTORY)

    def test_plan_only_and_end_to_end_resume(self):
        prior = engine.empty()
        state, report = engine.cycle(CONFIG, HISTORY, prior, today=DAY)
        self.assertEqual(report["requestsAttempted"], 0)
        self.assertEqual(len(state["pages"]), 2)
        calls = []
        first, report = self.run_pass(prior, DAY, calls)
        self.assertEqual(set(calls), {GRASPOP, SUMMER})
        self.assertEqual(len(first["pages"]), 5)
        self.assertEqual(prior, engine.empty())
        same, report = self.run_pass(first, DAY, calls)
        self.assertEqual(same, first)
        self.assertEqual(report["requestsAttempted"], 0)
        day2 = DAY + dt.timedelta(days=1)
        second, report = self.run_pass(first, day2, calls)
        self.assertEqual(set(calls[-2:]), {G1996, S2025})
        self.assertEqual(report["rosterPages"], 2)
        day3 = day2 + dt.timedelta(days=1)
        third, report = self.run_pass(second, day3, calls)
        self.assertEqual(calls[-1], G2025)
        self.assertEqual(report["rosterPages"], 3)
        rows = engine.nominations(third, CONFIG, HISTORY, today=day3)
        self.assertEqual(len(rows), 7)
        self.assertTrue(all(not r["admissionAllowed"] and not r["performanceVerified"] for r in rows))
        self.assertNotIn("Tickets", {r["artistName"] for r in rows})
        self.assertEqual(report["admissionsAdded"], 0)
        self.assertFalse(report["publicationAllowed"])

    def test_failure_retains_prior_and_budget(self):
        calls = []
        first, _ = self.run_pass(engine.empty(), DAY, calls, limit=1)
        self.assertEqual(len(calls), 1)
        def fail(url):
            calls.append(url)
            raise OSError("429")
        second, report = engine.cycle(CONFIG, HISTORY, first, today=DAY+dt.timedelta(days=1),
                                      fetch=fail, limit=1)
        self.assertEqual(report["requestsAttempted"], 1)
        held = [p for p in second["pages"].values() if p["status"] == "held"]
        self.assertEqual(len(held), 1)
        self.assertEqual(held[0]["nextAttempt"], (DAY + dt.timedelta(days=15)).isoformat())

    def test_crash_after_reservation_cannot_repeat_request(self):
        saved = []
        calls = []
        def crash(url):
            calls.append(url)
            self.assertEqual(saved[-1]["pages"][url]["lastAttempt"], DAY.isoformat())
            raise RuntimeError("interrupted after reservation")
        with self.assertRaises(RuntimeError):
            engine.cycle(CONFIG, HISTORY, engine.empty(), today=DAY, fetch=crash,
                         limit=1, checkpoint=saved.append)
        self.assertEqual(len(calls), 1)
        other = calls[0]
        self.run_pass(saved[-1], DAY, calls)
        self.assertEqual(calls.count(other), 1)

    def test_failed_refresh_does_not_remove_previous_roster(self):
        first, _ = self.run_pass(engine.empty(), DAY, [])
        second, _ = self.run_pass(first, DAY + dt.timedelta(days=1), [])
        old = copy.deepcopy(second["pages"][G1996]["snapshots"])
        self.assertTrue(old)
        day = DAY + dt.timedelta(days=181)
        def fail(url):
            raise OSError("network")
        # Remove other due pages from the budget for this fixture only.
        for u, p in second["pages"].items():
            if u != G1996:
                p["nextAttempt"] = (day + dt.timedelta(days=1)).isoformat()
        result, _ = engine.cycle(CONFIG, HISTORY, second, today=day, fetch=fail)
        self.assertEqual(result["pages"][G1996]["snapshots"], old)
        self.assertEqual(result["pages"][G1996]["status"], "held")

    def test_recurrent_roster_remains_latest_without_losing_history(self):
        config = dict(CONFIG, festivals=[CONFIG["festivals"][0]])
        first, _ = engine.cycle(config, HISTORY, engine.empty(), today=DAY,
                               fetch=PAGES.__getitem__)
        day = DAY + dt.timedelta(days=1)
        state, _ = engine.cycle(config, HISTORY, first, today=day,
                               fetch=PAGES.__getitem__)
        original = copy.deepcopy(state["pages"][G1996]["snapshots"][0])
        changed = '<h2>Played AT GMM in 1996</h2><ul><li>Different Band</li></ul>'
        for html in (changed, PAGES[G1996], PAGES[G1996]):
            day += dt.timedelta(days=180)
            for url, page in state["pages"].items():
                if url != G1996:
                    page["nextAttempt"] = (day + dt.timedelta(days=1)).isoformat()
            state, report = engine.cycle(config, HISTORY, state, today=day,
                                        fetch=lambda url: html, limit=1)
            self.assertEqual(report["requestsAttempted"], 1)
        snapshots = state["pages"][G1996]["snapshots"]
        self.assertEqual(len(snapshots), 3)
        self.assertEqual(snapshots[0], original)
        self.assertEqual(snapshots[1]["names"], ["Different Band"])
        self.assertEqual(snapshots[2]["documentSha256"], original["documentSha256"])
        self.assertEqual(snapshots[2]["names"], original["names"])
        self.assertGreater(snapshots[2]["observedOn"], snapshots[1]["observedOn"])
        from scripts import music_festival_archive_nominations as bridge
        class Index:
            def lookup(self, name):
                return {"status": "unknown"}
        self.assertEqual(bridge.eligible(state, config, HISTORY, today=day,
                                         name_index=Index()),
                         ["Iron Maiden", "Morbid Angel"])
        bad_duplicate = copy.deepcopy(state)
        bad_duplicate["pages"][G1996]["snapshots"].append(copy.deepcopy(snapshots[2]))
        bad_names = copy.deepcopy(state)
        bad_names["pages"][G1996]["snapshots"][2]["names"] = ["Forged Band"]
        rows = engine.registry(config, HISTORY)
        for invalid in (bad_duplicate, bad_names):
            with self.assertRaises(ValueError):
                engine.validate(invalid, rows, day)

    def test_reject_unsafe_urls_and_malformed_rosters(self):
        for url in (GRASPOP+"/2025?x=1", GRASPOP+"/2025#x",
                    "https://www.graspop.be.evil.example/en/history/2025",
                    "https://www.graspop.be/en/history/2025/other"):
            self.assertIsNone(engine.edition_year("graspop-history", url))
        for html in ('<h2>Played AT GMM in 1997</h2><ul><li>Wrong year</li></ul>',
                     '<h2>Played AT GMM in 1996</h2><ul><li>Outer<ul><li>Nested</li></ul></li></ul>',
                     '<script><h2>Played AT GMM in 1996</h2><ul><li>Fake</li></ul></script>'):
            with self.assertRaises(ValueError):
                engine.extract("graspop-history", G1996, html, DAY)

    def test_checkpoint_cannot_authorize_or_inject_network_target(self):
        first, _ = self.run_pass(engine.empty(), DAY, [])
        for bad in (dict(first, admissionAllowed=True),
                    dict(first, pages={**first["pages"], "https://evil.example/": first["pages"][GRASPOP]})):
            with self.assertRaises(ValueError):
                self.run_pass(bad, DAY, [])

    def test_committed_seed_registry_is_extensible(self):
        root = Path(__file__).resolve().parents[1]
        config = json.loads((root / engine.REGISTRY).read_text(encoding="utf-8"))
        history = json.loads((root / engine.HISTORY).read_text(encoding="utf-8"))
        rows = engine.registry(config, history)
        self.assertGreaterEqual(len(rows), 200)
        self.assertEqual(sum(bool(r["adapter"]) for r in rows.values()), 4)
        self.assertEqual(rows["alcatraz"]["adapter"], "alcatraz-history")
        self.assertIn("hellfest", rows)
        self.assertIn("motocultor-festival", rows)
        self.assertEqual(rows["party-san"]["adapter"], "party-san-history")
        self.assertNotIn("party-san-metal-open-air", rows)

class ArchiveAuthorityJoinTests(unittest.TestCase):
    def test_current_year_legacy_roster_is_historical_observation_not_yet_current(self):
        config = dict(CONFIG, festivals=[CONFIG["festivals"][0]])
        state, _ = engine.cycle(config, HISTORY, engine.empty(), today=DAY,
                               fetch=lambda _: '<a href="/en/history/2026">2026</a>')
        day = DAY + dt.timedelta(days=1)
        state, _ = engine.cycle(config, HISTORY, state, today=day,
                               fetch=lambda _: '<h2>Played AT GMM in 2026</h2><ul><li>Example</li></ul>')
        plan = engine.review_plan(state, config, HISTORY, HISTORY, today=day)
        self.assertEqual(plan["counts"], {"new_archive_candidate": 1})
        self.assertEqual(plan["currentSummary"]["currentRosterLabels"], 0)
        later = engine.review_plan(state, config, HISTORY, HISTORY, today=day+dt.timedelta(days=1))
        self.assertEqual(later["currentSummary"]["currentRosterLabels"], 1)

    def test_existing_membership_survives_unknown_and_homonymous_candidates(self):
        state, _ = engine.cycle(CONFIG, HISTORY, engine.empty(), today=DAY,
                               fetch=PAGES.__getitem__)
        day = DAY + dt.timedelta(days=1)
        state, _ = engine.cycle(CONFIG, HISTORY, state, today=day,
                               fetch=PAGES.__getitem__)
        from automation.concerts.festival_music_encyclopedia import stable_name_key
        admitted = "Iron Maiden"
        archive = {"schema": 2, "knownFestivals": [
            {"slug": "graspop-metal-meeting", "startDate": "1996-06-01",
             "endDate": "1996-06-02", "source": "https://example.org/archive",
             "lineup": ["Morbid Angel"]}],
            "manualEditorialAdmissions": {
                "schema": "grossesondes.music.manual-editorial-admissions.v1",
                "admissions": {stable_name_key(admitted): {
                    "name": admitted, "reviewedAt": DAY.isoformat(),
                    "sources": ["https://example.org/editorial"]}}}}
        original = copy.deepcopy(archive)
        plan = engine.review_plan(state, CONFIG, HISTORY, archive, today=day)
        rows = {r["artistName"]: r for r in plan["observations"]}
        self.assertEqual(rows["Iron Maiden"]["status"], "already_admitted_reference")
        self.assertEqual(rows["Morbid Angel"]["status"], "historical_corroboration_candidate")
        self.assertEqual(rows["Baest"]["status"], "new_archive_candidate")
        self.assertTrue(all(not r["admissionAllowed"] and not r["identityAuthenticated"]
                            and not r["eventPublicationAllowed"] for r in rows.values()))
        self.assertEqual(plan["admissionsAdded"], 0)
        self.assertEqual(archive, original)


if __name__ == "__main__":
    unittest.main()
