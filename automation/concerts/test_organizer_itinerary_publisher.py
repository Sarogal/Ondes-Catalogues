"""Offline exact event + real BAN/OSM parsers, from reconstructed source fields."""
import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import organizer_itinerary_publisher as publisher
import independent_named_site_geo as geo
import source_cross_domain_live_recheck as live
from test_artist_itinerary_witness import ARTIST_HTML, ARTIST_URL, private_report
from test_organizer_visible_itinerary import BASE, DAY, HTML, LINKS

SITE = {"id": "secret-place-saint-jean-de-vedas", "name": "Secret Place",
        "city": "Saint-Jean-de-Védas", "department": "34", "postalCode": "34430",
        "region": "Occitanie", "address": "25 rue Saint-Exupéry, ZI de la Lauze",
        "latitude": 43.5617771, "longitude": 3.841965}


def ban():
    return {"features": [{"properties": {"city": SITE["city"], "postcode": SITE["postalCode"],
                "street": "Rue Saint-Exupéry", "housenumber": "25", "type": "housenumber",
                "score": .95}, "geometry": {"type": "Point", "coordinates": [SITE["longitude"], SITE["latitude"]]}}]}


def osm(name="Secret Place", lat=43.5617771, lon=3.841965):
    return f'''<osm version="0.6"><node id="100" lat="{lat}" lon="{lon}"/>
    <node id="101" lat="{lat+0.00001}" lon="{lon}"/>
    <node id="102" lat="{lat}" lon="{lon+0.00001}"/>
    <way id="382485149"><nd ref="100"/><nd ref="101"/><nd ref="102"/><nd ref="100"/>
    <tag k="name" v="{name}"/><tag k="addr:city" v="Saint-Jean-de-Védas"/>
    <tag k="addr:postcode" v="34430"/><tag k="addr:street" v="Rue Saint-Exupéry"/>
    <tag k="addr:housenumber" v="25"/></way></osm>'''


class ItineraryPublisherReplayTests(unittest.TestCase):
    def setUp(self):
        check, = live.build(private_report((1,)), DAY, slot=2,
            fetch=lambda u,c: HTML if u == BASE else ARTIST_HTML)["itineraryChecks"]
        self.check = check
        self.target = publisher.target_from_check(check)
        self.calls = []

    def fetch(self, url, cache, *, organizer=HTML, artist=ARTIST_HTML, ban_data=None, osm_data=None):
        self.calls.append(url)
        if url == BASE:
            return organizer
        if url == ARTIST_URL:
            return artist
        if url.startswith(geo.BAN + "?"):
            self.assertEqual(parse_qs(urlsplit(url).query)["q"],
                             ["25 rue Saint-Exupéry 34430 Saint-Jean-de-Védas, France"])
            return json.dumps(ban() if ban_data is None else ban_data)
        if url.startswith(geo.OSM_MAP + "?"):
            return osm() if osm_data is None else osm_data
        self.fail("unexpected network destination: " + url)

    def test_secret_place_exact_bill_and_real_geography_parsers(self):
        before = copy.deepcopy(SITE)
        proof = publisher.replay(self.target, [SITE], DAY, fetch=self.fetch)
        self.assertEqual(proof["venueId"], SITE["id"])
        self.assertEqual(proof["officialArtistNames"], ["Gwydion", "Aktarum", "Razkhaal"])
        self.assertEqual(proof["officialGenreLabels"], ["Epic Folk metal", "Troll Metal", "Black Folk Metal"])
        self.assertEqual(proof["namedOsmUrl"], "https://www.openstreetmap.org/way/382485149")
        self.assertEqual(proof["ticketUrl"], LINKS[1])
        self.assertFalse(proof["ticketPageFetched"])
        self.assertTrue(proof["independentLocationVerified"])
        self.assertFalse(proof["publicationAllowed"])
        self.assertEqual(SITE, before)
        self.assertEqual(len(self.calls), 4)
        self.assertNotIn(LINKS[1], self.calls)

    def test_private_urls_and_wrong_site_are_not_authority(self):
        for update, venues in [({"artistPage": "https://example.org/tour"}, [SITE]),
                ({"sourcePage": "https://example.org/", "eventUrl": "https://example.org/"}, [SITE]),
                ({"city": "Montpellier"}, [SITE]), ({"department": "75"}, [SITE]),
                ({}, []), ({}, [SITE, dict(SITE, id="another-site")]),
                ({}, [dict(SITE, postalCode="75001")]), ({}, [dict(SITE, latitude=float("nan"))])]:
            with self.subTest(update=update, venues=len(venues)):
                self.calls.clear()
                with self.assertRaises(ValueError):
                    publisher.replay(dict(self.target, **update), venues, DAY, fetch=self.fetch)
                self.assertEqual(self.calls, [])

    def test_changed_sources_never_reach_geography(self):
        for mods in ({"organizer": HTML.replace("05/02/27", "15/02/27")},
                     {"organizer": HTML.replace("GWYDION (", "Annulé : GWYDION (")},
                     {"artist": ARTIST_HTML.replace("Saint-Jean-de-Védas", "Montpellier")},
                     {"artist": ARTIST_HTML.replace("Secret Place – Gwydion", "Secret Place – Cancelled Gwydion")},
                     {"organizer": HTML.replace("Epic Folk metal", "Pop").replace("Troll Metal", "Pop").replace("Black Folk Metal", "Pop")}):
            with self.subTest(mods=list(mods)):
                self.calls.clear()
                with self.assertRaises(ValueError):
                    publisher.replay(self.target, [SITE], DAY,
                        fetch=lambda u,c: self.fetch(u,c,**mods))
                self.assertLessEqual(len(self.calls), 2)

    def test_wrong_address_osm_or_published_pin_never_proves_location(self):
        bad = ban(); bad["features"][0]["properties"]["housenumber"] = "26"
        for site, mods in [(SITE, {"ban_data": bad}), (SITE, {"osm_data": osm("Other room")}),
                           (SITE, {"osm_data": osm(lat=43.6)}),
                           (dict(SITE, latitude=43.6), {})]:
            with self.subTest(mods=list(mods), lat=site["latitude"]):
                with self.assertRaises(ValueError):
                    publisher.replay(self.target, [site], DAY,
                        fetch=lambda u,c: self.fetch(u,c,**mods))

    def test_real_publisher_gate_and_private_intake_preview(self):
        from automation.concerts import dynamic_first_party_venue_proposals as proposals
        from automation.concerts import approval_preflight as preflight
        from automation.concerts import organizer_itinerary_publisher as gate
        from scripts import concerts_cloud_sync as cloud
        catalogue = {"schemaVersion": 1, "venues": [SITE], "artists": [], "events": []}
        before = {"schema": "grossesondes.concert.approvals.v1", "approvals": []}
        report = live.build(private_report((1,)), DAY, slot=2,
            fetch=lambda u,c: HTML if u == BASE else ARTIST_HTML)
        preview, stats = proposals.build(report, catalogue, before, DAY, limit=1, fetch=self.fetch)
        self.assertEqual(stats["examined"], 1)
        self.assertEqual(stats["stateCounts"]["organizer_itinerary_proposals"], 1)
        approval, = preview["approvals"]
        self.assertEqual(before["approvals"], [])
        self.assertEqual(approval["event"]["sourceType"], "organisateur")
        self.assertEqual(approval["event"]["ticketUrl"], LINKS[1])
        self.assertEqual(approval["event"]["title"], "Gwydion + Aktarum + Razkhaal")
        self.assertIsNone(approval["event"]["time"])
        self.assertEqual(preflight.check_append_only(before, preview, DAY), [approval])
        # The real production approval gateway independently replays the
        # four source responses, not the previously constructed facts.
        self.calls.clear()
        with patch.object(gate.probe, "safe_fetch", side_effect=self.fetch):
            event, artists = cloud.validate_approval(approval, {SITE["id"]: SITE}, {}, DAY)
        self.assertEqual(event, approval["event"])
        self.assertEqual(len(artists), 3)
        self.assertEqual(len(self.calls), 4)
        # No edited signed field can survive exact reconstruction.
        for field, value in (("artistIds", ["gwydion"]), ("ticketUrl", LINKS[0]),
                             ("genres", ["Metal"]), ("time", "19:00"), ("status", "cancelled")):
            bad = copy.deepcopy(approval); bad["event"][field] = value
            with self.subTest(field=field), patch.object(gate.probe, "safe_fetch", side_effect=self.fetch):
                with self.assertRaises(ValueError):
                    cloud.validate_approval(bad, {SITE["id"]: SITE}, {}, DAY)
        duplicate = dict(catalogue, events=[event])
        with self.assertRaises(ValueError):
            gate.propose(self.check, duplicate, DAY, fetch=self.fetch)

    def test_full_catalogue_merge_preserves_signed_historical_location(self):
        from automation.concerts import organizer_itinerary_publisher as gate
        from scripts import concerts_cloud_sync as cloud
        root = Path(__file__).resolve().parents[2]
        reference = json.loads((root / "docs/grossesondes/concerts-reference.json").read_text())
        catalogue = copy.deepcopy(reference)
        catalogue["venues"] = cloud.corrected_reference_venues(reference, secret_place=True)
        location = next(v for v in catalogue["venues"] if v["id"] == SITE["id"])
        location.update(cloud.SECRET_PLACE_LOCATION_FIX)
        approval = gate.propose(self.check, catalogue, DAY, fetch=self.fetch)
        checked = "2026-11-02"
        correction = {"venueId": SITE["id"], "reviewDecision": "approved",
                      "reviewedBy": "independent-official-verifier", "reviewedAt": checked,
                      "venuePatch": copy.deepcopy(cloud.SECRET_PLACE_LOCATION_FIX),
                      "officialEvidence": [
                          {"proofType": "official-venue-address", "url": cloud.SECRET_PLACE_LOCATION_OFFICIAL,
                           "checkedAt": checked, "checkedFields": ["name", "address", "postalCode", "city"]},
                          {"proofType": "openstreetmap-venue-way", "url": cloud.SECRET_PLACE_LOCATION_OSM,
                           "checkedAt": checked, "checkedFields": ["venueName", "coordinates"]}]}
        ledger = {"schema": cloud.SCHEMA, "approvals": [approval], "referenceVenueCorrections": [correction]}
        with patch.object(gate.probe, "safe_fetch", side_effect=self.fetch):
            published, counts = cloud.merge(reference, catalogue, ledger, DAY)
        self.assertEqual(counts["newEvents"], 1, counts)
        self.assertEqual(len(published["events"]), len(reference["events"]) + 1)
        event = next(e for e in published["events"] if e["id"] == approval["event"]["id"])
        self.assertEqual(event["title"], "Gwydion + Aktarum + Razkhaal")
        self.assertEqual(event["ticketUrl"], LINKS[1])
        self.assertEqual(event["date"], "2027-02-05")
        self.assertEqual(event["venueId"], SITE["id"])
        self.assertEqual(next(v for v in published["venues"] if v["id"] == SITE["id"]), location)

    def test_arbitrary_address_suffix_is_not_stripped(self):
        site = dict(SITE, address="25 rue Saint-Exupéry, rue Inconnue")
        self.assertEqual(publisher._street_site(site), site)


if __name__ == "__main__":
    unittest.main()
