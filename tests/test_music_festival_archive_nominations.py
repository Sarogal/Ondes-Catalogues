"""Private archive to existing qualification route; no extra network budget."""
import datetime as dt
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

# The production preflight runs this subset in a fresh Python process.
# Concert collectors use sibling imports in both CLI and package contexts.
CONCERTS = str(Path(__file__).resolve().parents[1] / "automation" / "concerts")
if CONCERTS not in sys.path:
    sys.path.insert(0, CONCERTS)

from automation.concerts import open_world_wikidata as directory
from scripts import music_booking_roster_nominations as roster
from scripts import music_festival_archive_engine as engine
from scripts import music_festival_archive_nominations as bridge
from test_music_targeted_admission_plan import DAY, run, entry


class Index:
    def lookup(self, name):
        return {"status": {"Known": "accepted_identity_candidate",
                           "Refused": "known_not_accepted",
                           "Homonym": "ambiguous"}.get(name, "unknown")}


CONFIG = {"schema": engine.CONFIG_SCHEMA, "festivals": [
    {"slug": "graspop-metal-meeting", "name": "Graspop", "country": "Belgium",
     "adapter": "graspop-history"}]}
HISTORY = {"schema": 2, "knownFestivals": []}
ROOT = engine.ADAPTERS["graspop-history"][0]


def observed(names, year=2024):
    state, _ = engine.cycle(CONFIG, HISTORY, engine.empty(), today=DAY-dt.timedelta(days=1),
                            fetch=lambda url: f'<a href="/en/history/{year}">{year}</a>')
    state, _ = engine.cycle(CONFIG, HISTORY, state, today=DAY,
                            fetch=lambda url: f'<h2>Played AT GMM in {year}</h2><ul>'
                            + "".join(f"<li>{n}</li>" for n in names) + "</ul>")
    return state


class ArchiveNominationTests(unittest.TestCase):
    def test_only_unknown_unambiguous_past_editions(self):
        names = ["Known", "Refused", "Homonym", "Accént", "Accent", "TBA",
                 "DJ Set", "New Band", "Second Band"]
        state = observed(names)
        result = bridge.eligible(state, CONFIG, HISTORY, today=DAY, name_index=Index())
        self.assertEqual(result, ["New Band", "Second Band"])
        self.assertFalse(state["admissionAllowed"])
        self.assertEqual(bridge.eligible(observed(["New Band"], 2026), CONFIG, HISTORY,
                                        today=DAY, name_index=Index()), [])

    def test_shared_queue_no_extra_budget_and_no_admission(self):
        archive = dict(HISTORY, **{bridge.FIELD: ["Archive One", "Archive Two", "Archive Three"]})
        # The field uses deterministic exact-name ordering.
        archive[bridge.FIELD] = sorted(archive[bridge.FIELD])
        with patch.object(directory, "research", return_value={"status": "not_found"}) as research:
            out = directory.build({"schema": "grossesondes.concert.intake.v1", "items": {}},
                                  DAY, archive=archive, booking_names=["Agency"],
                                  wacken_names=["Wacken"], summer_breeze_names=["Summer"],
                                  request=lambda _: None)
        self.assertEqual(out["namesChecked"], 2)
        self.assertEqual(research.call_count, 2)
        self.assertFalse(out["publicationAllowed"])
        self.assertEqual(out["approvalsProposed"], 0)

    def test_planner_route_is_existing_identity_qualification(self):
        archive = dict(HISTORY, **{bridge.FIELD: ["New Band"]})
        result = run([], [entry("New Band", "Q123")], archive=archive)
        self.assertEqual(result["eligibleCandidates"], 1)
        self.assertTrue(result["candidates"][0]["archiveRosterNomination"])
        self.assertFalse(result["candidates"][0]["historicalNomination"])
        self.assertIsNone(result["candidates"][0]["latestHistoricalDate"])
        self.assertEqual(result["candidates"][0]["route"], "wikidata_only")
        self.assertFalse(result["admissionAllowed"])
        # Exact cross-source collisions stay out of the roster.
        conflict = dict(HISTORY, **{bridge.FIELD: ["Accént"]})
        self.assertEqual(run([], [entry("Accént", "Q123")], archive=conflict,
                             booking_names=["Accent"])["eligibleCandidates"], 0)

    def test_attach_committed_checkpoint_only(self):
        from scripts import music_festival_archive_production as prod
        raw = prod.store.encode(observed(["New Band", "Known"]))
        with patch.object(prod.match, "check_checkout"), patch.object(prod, "read_raw", return_value=raw) as read, \
                patch.object(prod.store, "git", side_effect=[prod.store.encode(CONFIG), prod.store.encode(HISTORY)]), \
                patch.object(roster, "committed_index", return_value=Index()):
            result = bridge.attach("pub","base","private","base",HISTORY,today=DAY)
        read.assert_called_once_with("private", "base")
        self.assertEqual(bridge.labels(result), ["New Band"])
        self.assertNotIn(bridge.FIELD, HISTORY)

    def test_optional_private_memory_not_an_authority_and_missing_preserved(self):
        from scripts import music_festival_archive_production as prod
        with patch.object(prod.match, "check_checkout"), patch.object(prod, "read_raw", return_value=None):
            self.assertIs(bridge.attach("pub","base","private","base",HISTORY,today=DAY), HISTORY)
        with patch.object(prod.match, "check_checkout"), patch.object(prod, "read_raw", side_effect=ValueError):
            with self.assertWarns(RuntimeWarning):
                self.assertIs(bridge.attach("pub","base","private","base",HISTORY,today=DAY), HISTORY)
        from automation.concerts import music_editorial_profiles as editorial
        self.assertEqual(editorial.membership(dict(HISTORY, **{bridge.FIELD:["New Band"]}), DAY), {})


if __name__ == "__main__":
    unittest.main()
