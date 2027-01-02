"""Private named-venue discovery and genuine DILA/BAN proof, offline fixtures."""
from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
from ptitesondes_private_puppet_venue_research import build_venue_plan, research_batch
from ptitesondes_private_puppet_memory import reconcile_puppet_memory
from ptitesondes_private_puppet_qualification_memory import reconcile_qualification_memory
from ptitesondes_private_puppet_sessions import inspect_independent_puppet_programme
from test_ptitesondes_unnumbered_official_geo_proof import directory, CITY, POINT

DAY = date(2027, 1, 2)
VENUE = "Théâtre Exemple"
SOURCE = "https://theatre-exemple.fr/spectacle"
MUNICIPAL = "https://www.ville-les-bois.fr/lieux/theatre"


def report(*, ref="a" * 64, municipal=None, status=None, city=CITY, venue=VENUE,
           source=SOURCE, show_date="2027-02-10T15:30+01:00", schedule="10"):
    node = {"@type": "TheaterEvent", "name": "Guignol au jardin",
            "startDate": show_date, "location": {"name": venue, "address": {"addressLocality": city}}}
    if status:
        node["eventStatus"] = status
    html = ("<main><h1>Guignol au jardin</h1><p>Tout public dès 3 ans.</p>"
            "<p>Spectacle de marionnettes.</p><h2>Février 2027</h2>"
            f"<p>{schedule} à 15h30</p></main><script type='application/ld+json'>"
            + json.dumps(node) + "</script>")
    hint, screen = inspect_independent_puppet_programme(html, DAY)
    row = {"private_puppet_programme_hint": hint, "private_puppet_qualification_screen": screen}
    review = {"publication_ready": False, "public_writes": 0}
    if municipal:
        review["private_research_reviews"] = [{**row, "source_url": source, "municipal_url": municipal}]
    else:
        review["private_oa_url_reviews"] = [{**row, "url": source}]
    return {"ref": ref, "day": DAY.isoformat(), "review": review}


def memories(*reports):
    return (reconcile_puppet_memory(None, list(reports), DAY)[0],
            reconcile_qualification_memory(None, list(reports), DAY)[0])


def municipal_html():
    payload = {"@type": "PerformingArtsTheater", "name": VENUE,
               "address": {"@type": "PostalAddress", "streetAddress": "12 rue des Tilleuls",
                           "postalCode": "12345", "addressLocality": CITY, "addressCountry": "FR"}}
    return "<html><script type='application/ld+json'>" + json.dumps(payload) + "</script></html>"


def ban(candidate):
    return {"type": "FeatureCollection", "features": [{"type": "Feature",
        "properties": {"type": "housenumber", "postcode": candidate["postcode"],
                       "housenumber": candidate["housenumber"], "city": candidate["city"],
                       "label": candidate["address_query"], "score": .99},
        "geometry": {"type": "Point", "coordinates": [POINT[1], POINT[0]]}}]}


def osm(url=MUNICIPAL, *, duplicate=False, missing_city=False):
    tags = {"name": VENUE, "website": url}
    if not missing_city:
        tags["addr:city"] = CITY
    obj = {"type": "way", "id": 42, "tags": tags, "center": {"lat": 0, "lon": 0}}
    return {"elements": [obj, {**obj, "id": 43}] if duplicate else [obj]}


def run(mem, previous=None, **overrides):
    callbacks = {"directory_fetch": Mock(return_value=directory()),
                 "municipal_read": Mock(return_value=(MUNICIPAL, municipal_html())),
                 "ign_fetch": Mock(side_effect=ban), "osm_fetch": Mock(return_value=osm())}
    callbacks.update(overrides)
    state, out = research_batch(*mem, previous, DAY, **callbacks)
    return state, out, callbacks


class PuppetVenueResearchTests(unittest.TestCase):
    def test_exact_municipal_provenance_without_oa_uid_uses_real_proof(self):
        mem = memories(report(municipal=MUNICIPAL))
        state, out, calls = run(mem)
        result = out["private_results"][0]
        self.assertEqual(result["status"], "independent_named_venue_address_located")
        self.assertEqual((result["private_named_venue_evidence"]["lat"],
                          result["private_named_venue_evidence"]["lng"]), POINT)
        self.assertFalse(result["event_location_verified"])
        self.assertFalse(result["publication_ready"])
        self.assertEqual(out["public_writes"], 0)
        calls["osm_fetch"].assert_not_called()
        calls["ign_fetch"].assert_called_once()
        self.assertEqual(state["sequence"], 1)
        self.assertNotIn(VENUE, json.dumps(out["summary"]))

    def test_oa_only_discovers_municipal_page_using_named_osm_not_map_coordinates(self):
        _, out, calls = run(memories(report()))
        result = out["private_results"][0]
        self.assertEqual(result["status"], "independent_named_venue_address_located")
        calls["osm_fetch"].assert_called_once_with(CITY, VENUE)
        calls["municipal_read"].assert_called_once_with(MUNICIPAL, CITY, directory())
        self.assertEqual(result["private_named_venue_evidence"]["lat"], POINT[0])

    def test_adverse_and_conflict_do_not_enter_network_research(self):
        mem = memories(report(), report(status="EventCancelled"),
                       report(source=SOURCE + "/autre"), report(source=SOURCE + "/autre", venue="Autre Théâtre"))
        _, out, calls = run(mem)
        self.assertEqual(out["summary"]["puppet_venue_research_groups"], 0)
        self.assertEqual(out["summary"]["puppet_venue_research_held"],
                         {"adverse_status_requires_independent_review": 1,
                          "identity_conflict_requires_independent_review": 1})
        for callback in calls.values():
            callback.assert_not_called()

    def test_missing_fields_never_combined_across_observations(self):
        groups, summary = build_venue_plan(*memories(
            report(city=None), report(venue=None)), DAY)
        self.assertEqual(groups, [])
        self.assertEqual(summary["puppet_venue_research_held"],
                         {"named_venue_and_city_not_observed_together": 1})

    def test_repeated_shows_group_venue_not_event_identities(self):
        mem = memories(report(), report(source=SOURCE + "/autre"))
        groups, summary = build_venue_plan(*mem, DAY)
        self.assertEqual(len(groups), 1)
        self.assertEqual(summary["puppet_venue_research_start_claims"], 2)
        self.assertEqual(len(set(groups[0]["claim_ids"])), 2)
        _, out, calls = run(mem)
        calls["ign_fetch"].assert_called_once()
        self.assertEqual(len(out["private_results"][0]["claim_ids"]), 2)

    def test_ambiguous_osm_untrusted_website_or_missing_city_blocks_read(self):
        for response in (osm(duplicate=True), osm("https://unrelated.fr/theatre"), osm(missing_city=True)):
            _, out, calls = run(memories(report()), osm_fetch=Mock(return_value=response))
            self.assertIsNone(out["private_results"][0]["private_named_venue_evidence"])
            calls["municipal_read"].assert_not_called()
            calls["ign_fetch"].assert_not_called()

    def test_municipal_programme_without_address_falls_back_to_named_venue_page(self):
        agenda = "https://www.ville-les-bois.fr/agenda"
        reader = Mock(side_effect=[(agenda, "<main><h1>Agenda</h1></main>"),
                                   (MUNICIPAL, municipal_html())])
        _, out, calls = run(memories(report(municipal=agenda)), municipal_read=reader)
        self.assertEqual(out["private_results"][0]["status"], "independent_named_venue_address_located")
        self.assertEqual(reader.call_count, 2)
        calls["osm_fetch"].assert_called_once()
        calls["ign_fetch"].assert_called_once()

    def test_wrong_municipal_authority_no_osm_or_page_access(self):
        _, out, calls = run(memories(report()), directory_fetch=Mock(return_value={"total_count": 0, "results": []}))
        self.assertEqual(out["private_results"][0]["status"], "municipal_authority_missing_or_ambiguous")
        calls["municipal_read"].assert_not_called()
        calls["osm_fetch"].assert_not_called()

    def test_ban_mismatch_never_places_event(self):
        _, out, _ = run(memories(report()), ign_fetch=Mock(return_value={"type": "FeatureCollection", "features": []}))
        self.assertIsNone(out["private_results"][0]["private_named_venue_evidence"])
        self.assertFalse(out["private_results"][0]["event_location_verified"])

    def test_expired_and_legacy_no_qualification_never_create_tasks(self):
        start, qualification = memories(report())
        groups, summary = build_venue_plan(start, qualification, date(2027, 3, 1))
        self.assertEqual(groups, [])
        self.assertEqual(summary["puppet_venue_research_held"], {"expired": 1})
        groups, summary = build_venue_plan(start, None, DAY)
        self.assertEqual(groups, [])
        self.assertEqual(summary["puppet_venue_research_held"], {"qualification_missing": 1})

    def test_bounded_rotation_and_forged_memory(self):
        mem = memories(report(), report(source=SOURCE + "/a", venue="Autre Théâtre"))
        capture = Mock(return_value={"elements": []})
        state, first, _ = run(mem, limit=1, osm_fetch=capture)
        second_state, second, _ = run(mem, previous=state, limit=1, osm_fetch=capture)
        self.assertNotEqual(first["private_results"][0]["group_id"],
                            second["private_results"][0]["group_id"])
        self.assertEqual(second_state["sequence"], 2)
        invalid = deepcopy(mem[0])
        invalid["claims"][0]["id"] = "fraud"
        with self.assertRaises(ValueError):
            build_venue_plan(invalid, mem[1], DAY)


if __name__ == "__main__":
    unittest.main()
