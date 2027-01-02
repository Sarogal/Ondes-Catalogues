"""Offline-only tests of exact municipal organizer claim corroboration."""
from datetime import date
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
from ptitesondes_private_puppet_organizer_research import build_organizer_plan, research_batch
from ptitesondes_private_puppet_sessions import inspect_independent_puppet_programme
from test_ptitesondes_private_puppet_venue_research import memories, DAY, CITY, VENUE, SOURCE
from test_ptitesondes_unnumbered_official_geo_proof import directory

MUNICIPAL = "https://www.ville-les-bois.fr/agenda"
ORG = "Association des amis du théâtre"


def node(*, day=10, organizer=ORG, **extra):
    result = {"@type": "TheaterEvent", "name": "Guignol au jardin",
              "startDate": f"2027-02-{day:02d}T15:30+01:00",
              "location": {"name": VENUE, "address": {"addressLocality": CITY}},
              "performer": {"name": ORG}, **extra}
    if organizer is not None:
        result["organizer"] = {"name": organizer}
    return result


def page(*nodes, source=SOURCE, link=True, hidden=False):
    anchor = f'<a {"hidden" if hidden else ""} href="{source}">Spectacle</a>' if link else ""
    return anchor + "<script type='application/ld+json'>" + json.dumps(list(nodes)) + "</script>"


def report(*, municipal=MUNICIPAL, source=SOURCE, day=10, ref="a"*64, **kwargs):
    html = ("<main><h1>Guignol au jardin</h1><p>Tout public dès 3 ans.</p>"
            "<p>Spectacle de marionnettes.</p><h2>Février 2027</h2>"
            f"<p>{day} à 15h30</p></main>" + page(node(day=day, **kwargs)))
    hint, screen = inspect_independent_puppet_programme(html, DAY)
    row = {"private_puppet_programme_hint": hint, "private_puppet_qualification_screen": screen}
    review = {"publication_ready": False, "public_writes": 0}
    if municipal:
        review["private_research_reviews"] = [{**row, "source_url": source, "municipal_url": municipal}]
    else:
        review["private_oa_url_reviews"] = [{**row, "url": source}]
    return {"ref": ref, "day": DAY.isoformat(), "review": review}


def run(mem, html, previous=None, **extra):
    calls = {"directory_fetch": Mock(return_value=directory()),
             "municipal_read": Mock(return_value=(MUNICIPAL, html))}
    state, out = research_batch(*mem, previous, DAY, **calls, **extra)
    return state, out, calls


class OrganizerResearchTests(unittest.TestCase):
    def test_explicit_role_corroborated_not_verified(self):
        _, out, calls = run(memories(report()), page(node()))
        result = out["private_results"][0]
        self.assertEqual(result["status"], "municipal_organizer_claim_corroborated_private")
        self.assertEqual(result["private_organizer_corroboration"]["organizer_claim"], ORG)
        self.assertFalse(result["organizer_verified"])
        self.assertFalse(result["publication_ready"])
        self.assertEqual(out["public_writes"], 0)
        self.assertNotIn(ORG, json.dumps(out["summary"]))
        calls["municipal_read"].assert_called_once()

    def test_performer_only_wrong_organizer_or_venue(self):
        for candidate, expected in ((node(organizer=None), "municipal_explicit_role_or_identity_not_matched"),
                                    (node(organizer="Autre association"), "municipal_explicit_identity_conflict"),
                                    (node(location={"name": "Autre salle", "address": {"addressLocality": CITY}}),
                                     "municipal_explicit_identity_conflict")):
            _, out, _ = run(memories(report()), page(candidate))
            self.assertEqual(out["private_results"][0]["status"],
                             expected)
            self.assertIsNone(out["private_results"][0]["private_organizer_corroboration"])

    def test_wrong_date_or_conflicting_structured_nodes(self):
        for html, expected in ((page(node(day=11)), "municipal_exact_session_missing_or_ambiguous"),
                               (page(node(), node(organizer="Autre")), "municipal_exact_session_identity_conflict")):
            _, out, _ = run(memories(report()), html)
            self.assertEqual(out["private_results"][0]["status"],
                             expected)

    def test_adverse_veto_even_when_positive_exists(self):
        _, out, _ = run(memories(report()), page(node(), node(eventStatus="EventCancelled")))
        self.assertEqual(out["private_results"][0]["status"], "municipal_adverse_status_requires_review")

    def test_hidden_or_missing_links_not_corroborated(self):
        for html in (page(node(), link=False), page(node(), hidden=True)):
            _, out, _ = run(memories(report()), html)
            self.assertEqual(out["private_results"][0]["status"], "original_source_link_missing")

    def test_incomplete_or_same_domain_or_no_municipality_held(self):
        for r in (report(organizer=None), report(municipal=None),
                  report(source=MUNICIPAL + "/spectacle")):
            _, out, calls = run(memories(r), page(node()))
            self.assertEqual(out["private_results"], [])
            for cb in calls.values():
                cb.assert_not_called()

    def test_memory_conflict_or_cancelled_held(self):
        for variant in (report(organizer="Autre", ref="b"*64),
                        report(eventStatus="EventCancelled", ref="b"*64)):
            _, out, calls = run(memories(report(), variant), page(node()))
            self.assertEqual(out["private_results"], [])
            calls["directory_fetch"].assert_not_called()

    def test_repeated_page_read_once_distinct_sessions_and_rotation(self):
        mem = memories(report(), report(day=11, ref="b"*64))
        state, out, calls = run(mem, page(node(), node(day=11)))
        self.assertEqual(len(out["private_results"]), 2)
        calls["municipal_read"].assert_called_once()
        self.assertEqual(state["sequence"], 2)
        self.assertTrue(all(r["private_organizer_corroboration"] for r in out["private_results"]))
        _, next_out, _ = run(mem, page(node(), node(day=11)), state, limit=1)
        self.assertEqual(len(next_out["private_results"]), 1)

    def test_untrusted_municipality_no_page_read(self):
        mem = memories(report(municipal="https://unrelated.fr/agenda"))
        _, out, calls = run(mem, page(node()))
        self.assertEqual(out["private_results"][0]["status"], "municipal_authority_missing_or_ambiguous")
        calls["municipal_read"].assert_not_called()

    def test_strict_budget_and_invalid_cursor(self):
        _, out, calls = run(memories(report()), page(node()), clock=iter([0, 3]).__next__, time_budget=1)
        self.assertEqual(out["summary"]["stop_reason"], "time_budget")
        calls["directory_fetch"].assert_not_called()
        with self.assertRaises(ValueError):
            run(memories(report()), page(node()), previous={})


if __name__ == "__main__":
    unittest.main()
