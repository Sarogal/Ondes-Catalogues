"""Private qualification evidence must survive contradictory observations."""
from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ptitesondes_private_puppet_qualification_memory import (
    reconcile_qualification_memory, qualification_hold_reason,
)
from ptitesondes_private_puppet_sessions import inspect_independent_puppet_programme
from ptitesondes_private_puppet_memory import reconcile_puppet_memory

DAY = date(2027, 1, 2)
SOURCE = "https://theatre-exemple.fr/spectacle"


def report(*, status=None, venue="Théâtre Exemple", ref="a" * 64, day=DAY,
           source=SOURCE, source_date="2027-02-10T15:30+01:00", extra_nodes=()):
    event = {"@type": "TheaterEvent", "name": "Guignol au jardin",
             "startDate": source_date,
             "location": {"name": venue, "address": {"addressLocality": "Commune Exemple"}},
             "organizer": {"name": "Compagnie Exemple"}}
    if status:
        event["eventStatus"] = status
    html = ("<main><h1>Guignol au jardin</h1><p>Tout public dès 3 ans.</p>"
            "<p>Spectacle de marionnettes.</p><h2>Février 2027</h2>"
            "<p>10 à 15h30</p></main><script type='application/ld+json'>"
            + json.dumps([event, *extra_nodes]) + "</script>")
    hint, screen = inspect_independent_puppet_programme(html, day)
    return {"ref": ref, "day": day.isoformat(), "review": {
        "publication_ready": False, "public_writes": 0,
        "private_oa_url_reviews": [{"url": source,
            "private_puppet_programme_hint": hint,
            "private_puppet_qualification_screen": screen}]}}


class QualificationMemoryTests(unittest.TestCase):
    def test_positive_then_adverse_then_positive_stays_held(self):
        positive = report()
        cancelled = report(status="EventCancelled")
        memory, summary = reconcile_qualification_memory(None, [positive, cancelled], DAY)
        self.assertEqual(summary["puppet_qualification_claims_saved"], 1)
        self.assertEqual(summary["puppet_qualification_future_adverse_holds"], 1)
        self.assertEqual(len(memory["claims"][0]["observations"]), 2)
        original = deepcopy(memory)
        again, summary = reconcile_qualification_memory(memory, [cancelled, positive], DAY)
        self.assertEqual(memory, original)
        self.assertEqual(again, original)
        self.assertEqual(summary["puppet_qualification_observations_new"], 0)
        later = date(2027, 1, 3)
        updated, summary = reconcile_qualification_memory(memory, [report(day=later)], later)
        self.assertEqual(len(updated["claims"][0]["observations"]), 3)
        self.assertEqual(summary["puppet_qualification_future_adverse_holds"], 1)
        self.assertNotIn(SOURCE, json.dumps(summary))
        self.assertNotIn("Guignol", json.dumps(summary))

    def test_hold_only_claim_keeps_same_identity_as_later_discovery(self):
        memory, _ = reconcile_qualification_memory(None, [report(status="EventCancelled")], DAY)
        starts, _ = reconcile_puppet_memory(None, [report()], DAY)
        self.assertEqual(memory["claims"][0]["id"], starts["claims"][0]["id"])
        self.assertEqual(qualification_hold_reason(memory["claims"][0]),
                         "adverse_status_requires_independent_review")

    def test_distinct_venue_claims_are_sticky_conflict_not_merged(self):
        memory, summary = reconcile_qualification_memory(None, [
            report(), report(venue="Autre Théâtre")], DAY)
        self.assertEqual(summary["puppet_qualification_future_identity_holds"], 1)
        self.assertEqual(len(memory["claims"][0]["observations"]), 2)
        updated, summary = reconcile_qualification_memory(memory, [report()], DAY)
        self.assertEqual(updated, memory)
        self.assertEqual(summary["puppet_qualification_future_identity_holds"], 1)

    def test_same_page_ambiguous_status_and_distinct_source_identity(self):
        extra = {"@type": "TheaterEvent", "name": "Guignol au jardin",
                 "startDate": "2027-02-10T15:30+01:00",
                 "location": {"name": "Autre théâtre"}}
        memory, summary = reconcile_qualification_memory(None, [
            report(extra_nodes=(extra,)), report(source=SOURCE + "/autre")], DAY)
        self.assertEqual(summary["puppet_qualification_future_identity_holds"], 1)
        self.assertEqual(summary["puppet_qualification_future_without_known_hold_unverified"], 1)
        self.assertEqual(len(memory["claims"]), 2)

    def test_legacy_or_missing_screen_does_not_clear_and_expired_history_remains(self):
        memory, _ = reconcile_qualification_memory(None, [report(status="EventCancelled")], DAY)
        legacy = report()
        legacy["review"]["private_oa_url_reviews"][0].pop("private_puppet_qualification_screen")
        newer, summary = reconcile_qualification_memory(memory, [legacy], DAY)
        self.assertEqual(newer, memory)
        self.assertEqual(summary["puppet_qualification_future_adverse_holds"], 1)
        expired, summary = reconcile_qualification_memory(memory, [], date(2027, 3, 1))
        self.assertEqual(expired, memory)
        self.assertEqual(summary["puppet_qualification_future_adverse_holds"], 0)

    def test_forged_screen_hint_or_state_fails_closed(self):
        positive = report()
        def bad(mutator):
            value = deepcopy(positive)
            mutator(value["review"]["private_oa_url_reviews"][0])
            return value
        for item in (
                bad(lambda r: r["private_puppet_qualification_screen"].update(publication_ready=True)),
                bad(lambda r: r["private_puppet_qualification_screen"].update(held_adverse_or_ambiguous_date_count=1)),
                bad(lambda r: r["private_puppet_programme_hint"]["exact_start_claims"][0].update(start_local="16:00")),
                bad(lambda r: r["private_puppet_qualification_screen"]["private_session_claims"][0].update(status="approved")),
                bad(lambda r: r.update(url="https://127.0.0.1/a"))):
            with self.assertRaises(ValueError):
                reconcile_qualification_memory(None, [item], DAY)
        memory, _ = reconcile_qualification_memory(None, [positive], DAY)
        memory["claims"][0]["id"] = "fraud"
        with self.assertRaises(ValueError):
            reconcile_qualification_memory(memory, [], DAY)

    def test_bounded_memory_no_silent_history_loss(self):
        memory, _ = reconcile_qualification_memory(None, [report()], DAY)
        original = deepcopy(memory)
        with patch("ptitesondes_private_puppet_qualification_memory.MAX_CLAIMS", 1):
            with self.assertRaisesRegex(ValueError, "capacity_requires_partition"):
                reconcile_qualification_memory(memory, [report(source=SOURCE + "/autre")], DAY)
        with patch("ptitesondes_private_puppet_qualification_memory.MAX_OBSERVATIONS", 1):
            with self.assertRaisesRegex(ValueError, "capacity_requires_partition"):
                reconcile_qualification_memory(memory, [report(status="EventCancelled")], DAY)
        self.assertEqual(memory, original)


if __name__ == "__main__":
    unittest.main()
