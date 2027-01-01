"""One private source document, multiple dated editions, unchanged authority."""
import copy
import datetime as dt
import json
import unittest

from scripts import music_festival_archive_engine as engine
from scripts import music_festival_archive_nominations as bridge
from scripts import music_festival_archive_production as production

DAY = dt.date(2027, 1, 1)
ALCATRAZ = engine.ADAPTERS["alcatraz-history"][0]
GRASPOP = engine.ADAPTERS["graspop-history"][0]
CONFIG = {"schema": engine.CONFIG_SCHEMA, "festivals": [
    {"slug": "alcatraz", "name": "Alcatraz", "country": "Belgium", "adapter": "alcatraz-history"},
    {"slug": "graspop-metal-meeting", "name": "Graspop", "country": "Belgium", "adapter": "graspop-history"},
]}
HISTORY = {"schema": 2, "knownFestivals": []}


def card(year, names):
    return (f'<div class="card-body"><h2 class="card-title">{year}</h2>'
            f'<p class="card-text small">{names}</p></div>')


HTML = (card(2026, "New Band / Known / Shared / DJ Set / Accént")
        + card(2020, "") + card(2008, "Shared / Other Band / Accent")
        + card(2027, "Future Band / Future Two"))


class Index:
    def lookup(self, name):
        return {"status": "accepted_identity_candidate" if name == "Known" else "unknown"}


class MultiEditionArchiveTests(unittest.TestCase):
    def collect(self, *, prior=None, day=DAY, html=HTML, cfg=CONFIG, checkpoints=None):
        calls = []
        saved = [] if checkpoints is None else checkpoints

        def fetch(url):
            calls.append(url)
            self.assertEqual(saved[-1]["pages"][url]["lastAttempt"], day.isoformat())
            return html if url == ALCATRAZ else '<a href="/en/history/2008">2008</a>'

        state, report = engine.cycle(cfg, HISTORY, prior or engine.empty(),
                                     today=day, fetch=fetch, checkpoint=saved.append,
                                     daily_total_limit=1)
        return state, report, calls, saved

    def test_one_reserved_request_preserves_every_year_and_feeds_existing_bridge(self):
        state, report, calls, saved = self.collect()
        self.assertEqual(calls, [ALCATRAZ])
        self.assertEqual(report["rosterPages"], 1)
        self.assertEqual(report["observedLabels"], 8)
        self.assertEqual(len(saved), 2)
        self.assertEqual(saved[0]["pages"][ALCATRAZ]["snapshots"], [])
        self.assertEqual(saved[1], state)
        state = json.loads(json.dumps(state))
        snapshot = state["pages"][ALCATRAZ]["snapshots"][0]
        self.assertEqual(set(snapshot["editions"]), {"2008", "2026"})
        rows = engine.nominations(state, CONFIG, HISTORY, today=DAY)
        self.assertEqual(len(rows), 8)
        self.assertEqual({row["editionYear"] for row in rows if row["artistName"] == "Shared"}, {2008, 2026})
        self.assertTrue(all(row["sourceUrl"] == ALCATRAZ and not row["performanceVerified"]
                            and not row["admissionAllowed"] for row in rows))
        self.assertEqual(bridge.eligible(state, CONFIG, HISTORY, today=DAY, name_index=Index()),
                         ["New Band", "Other Band", "Shared"])
        self.assertFalse(state["admissionAllowed"])
        self.assertFalse(state["eventPublicationAllowed"])
        self.assertEqual(report["admissionsAdded"], 0)
        plan = engine.review_plan(state, CONFIG, HISTORY, HISTORY, today=DAY)
        self.assertEqual(plan["counts"], {"new_archive_candidate": 8})
        self.assertEqual(plan["currentSummary"],
                         {"currentRosterPages": 1, "currentRosterEditions": 2,
                          "currentRosterLabels": 8, "currentRosterReferences": 7,
                          "currentReferenceCounts": {"new_archive_candidate": 7}})
        self.assertTrue(all(not row["identityAuthenticated"] and not row["eventPublicationAllowed"]
                            for row in plan["observations"]))
        # Re-entry the same day cannot consume an extra page, even another host.
        same, report, calls, _ = self.collect(prior=state)
        self.assertEqual(same, state)
        self.assertEqual(report["requestsAttempted"], 0)
        self.assertEqual(calls, [])
        # Another origin still receives its normal turn on the next day.
        _, _, calls, _ = self.collect(prior=state, day=DAY + dt.timedelta(days=1))
        self.assertEqual(calls, [GRASPOP])

    def test_mixed_legacy_checkpoint_keeps_exact_payload(self):
        old_config = dict(CONFIG, festivals=[CONFIG["festivals"][1]])
        old, _, _, _ = self.collect(cfg=old_config, day=DAY-dt.timedelta(days=2))
        old, _ = engine.cycle(old_config, HISTORY, old, today=DAY-dt.timedelta(days=1),
                              fetch=lambda _: '<h2>Played AT GMM in 2008</h2><ul><li>Old Band</li></ul>')
        before = copy.deepcopy(old["pages"])
        state, _, calls, _ = self.collect(prior=old)
        self.assertEqual(calls, [ALCATRAZ])
        self.assertEqual({u: state["pages"][u] for u in before}, before)
        self.assertIn("Old Band", bridge.eligible(state, CONFIG, HISTORY, today=DAY, name_index=Index()))

    def test_refresh_holds_preserving_old_snapshot_then_uses_only_latest(self):
        config = dict(CONFIG, festivals=[CONFIG["festivals"][0]])
        state, _, _, _ = self.collect(cfg=config)
        first = copy.deepcopy(state["pages"][ALCATRAZ]["snapshots"])
        day = DAY + dt.timedelta(days=180)
        state, report, _, _ = self.collect(prior=state, cfg=config, day=day, html="invalid")
        self.assertEqual(report["attemptOutcomes"], {"document_held": 1})
        self.assertEqual(state["pages"][ALCATRAZ]["snapshots"], first)
        self.assertEqual(bridge.eligible(state, config, HISTORY, today=day, name_index=Index()), [])
        held = engine.review_plan(state, config, HISTORY, HISTORY, today=day)
        self.assertEqual(held["counts"], {"new_archive_candidate": 8})
        self.assertEqual(held["currentSummary"]["currentRosterReferences"], 0)
        day += dt.timedelta(days=14)
        state, _, _, _ = self.collect(prior=state, cfg=config, day=day,
                                      html=card(2026, "Replacement One / Replacement Two"))
        self.assertEqual(state["pages"][ALCATRAZ]["snapshots"][:1], first)
        self.assertEqual(bridge.eligible(state, config, HISTORY, today=day, name_index=Index()),
                         ["Replacement One", "Replacement Two"])
        refreshed = engine.review_plan(state, config, HISTORY, HISTORY, today=day)
        self.assertEqual(refreshed["counts"], {"new_archive_candidate": 10})
        self.assertEqual(refreshed["currentSummary"],
                         {"currentRosterPages": 1, "currentRosterEditions": 1,
                          "currentRosterLabels": 2, "currentRosterReferences": 2,
                          "currentReferenceCounts": {"new_archive_candidate": 2}})

    def test_current_reference_partition_uses_strongest_nominal_status_only_once(self):
        from automation.concerts.festival_music_encyclopedia import stable_name_key
        state, _, _, _ = self.collect()
        archive = {"schema": 2, "knownFestivals": [
            {"slug": "alcatraz", "startDate": "2008-08-03", "endDate": "2008-08-03",
             "source": "https://example.invalid/fixture", "lineup": ["Shared"]}],
            "manualEditorialAdmissions": {
                "schema": "grossesondes.music.manual-editorial-admissions.v1",
                "admissions": {stable_name_key("Known"): {
                    "name": "Known", "reviewedAt": DAY.isoformat(),
                    "sources": ["https://example.invalid/editorial"]}}}}
        summary = engine.review_plan(state, CONFIG, HISTORY, archive, today=DAY)
        self.assertEqual(summary["counts"], {"historical_corroboration_candidate": 1,
                         "already_admitted_reference": 1, "new_archive_candidate": 6})
        self.assertEqual(summary["currentSummary"]["currentReferenceCounts"],
                         {"historical_corroboration_candidate": 1,
                          "already_admitted_reference": 1, "new_archive_candidate": 5})
        self.assertEqual(summary["currentSummary"]["currentRosterReferences"], 7)
        self.assertEqual(summary["admissionsAdded"], 0)

    def test_ambiguous_latest_snapshot_not_counted_as_current(self):
        state, _, _, _ = self.collect()
        page = state["pages"][ALCATRAZ]
        page["snapshots"].append({"observedOn": DAY.isoformat(), "documentSha256": "0"*64,
                                  "editions": {"2008": ["Second Observation"]}})
        plan = engine.review_plan(state, CONFIG, HISTORY, HISTORY, today=DAY)
        self.assertEqual(plan["counts"], {"new_archive_candidate": 9})
        self.assertEqual(plan["currentSummary"],
                         {"currentRosterPages": 0, "currentRosterEditions": 0,
                          "currentRosterLabels": 0, "currentRosterReferences": 0,
                          "currentReferenceCounts": {}})
        self.assertEqual(bridge.eligible(state, CONFIG, HISTORY, today=DAY, name_index=Index()), [])

    def test_unsafe_targets_and_forged_years_held(self):
        state, _, _, _ = self.collect()
        rows = engine.registry(CONFIG, HISTORY)
        for forged in ("2027", "2007", "20x6"):
            bad = copy.deepcopy(state)
            bad["pages"][ALCATRAZ]["snapshots"][0]["editions"][forged] = ["Forged Band"]
            with self.assertRaises(ValueError):
                engine.validate(bad, rows, DAY)
        for url in (ALCATRAZ + "/2008", ALCATRAZ + "#2008", ALCATRAZ + "?year=2008"):
            self.assertIsNone(engine.edition_year("alcatraz-history", url))
            with self.assertRaises(ValueError):
                engine.capture("alcatraz-history", url, HTML, DAY)
        bad = copy.deepcopy(state)
        forged = copy.deepcopy(bad["pages"][ALCATRAZ]["snapshots"][0])
        forged["observedOn"] = (DAY - dt.timedelta(days=1)).isoformat()
        forged["editions"] = {"2008": ["Forged Label"]}
        bad["pages"][ALCATRAZ]["snapshots"].append(forged)
        with self.assertRaises(ValueError):
            engine.validate(bad, rows, DAY)
        bad = copy.deepcopy(state)
        bad["pages"][ALCATRAZ]["snapshots"][0]["names"] = ["Forged"]
        with self.assertRaises(ValueError):
            engine.validate(bad, rows, DAY)

    def test_production_allowlist_activates_only_reviewed_alcatraz_root(self):
        import sys
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import Mock, patch

        config = production.config_for_production(CONFIG)
        self.assertEqual(config["festivals"][0]["adapter"], "alcatraz-history")
        self.assertEqual(config["festivals"][1]["adapter"], "graspop-history")
        self.assertNotIn("summer-breeze-history", production.ACTIVE_ADAPTERS)
        fetch = Mock(return_value=HTML)
        fake = SimpleNamespace(FetchHeld=ValueError, safe_fetch=fetch)
        with tempfile.TemporaryDirectory() as tmp, \
                patch.dict(sys.modules, {"source_evidence_probe": fake}), \
                patch.object(sys, "path", list(sys.path)):
            output = Path(tmp) / "document.html"
            for url in (ALCATRAZ + "/2008", ALCATRAZ + "?year=2008", ALCATRAZ + "#2008",
                        "https://www.alcatraz.be/en/history", "http://alcatraz.be/en/history"):
                with self.assertRaises(ValueError):
                    production.child(url, output)
            fetch.assert_not_called()
            self.assertFalse(output.exists())
            production.child(ALCATRAZ, output)
            fetch.assert_called_once_with(ALCATRAZ, {})
            self.assertEqual(output.read_text(), HTML)
