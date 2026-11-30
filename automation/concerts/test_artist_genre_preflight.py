"""No-network tests for the private official artist genre evidence workflow."""
from __future__ import annotations

import copy
import datetime as dt
import json
import unittest

import artist_genre_knowledge as knowledge
import artist_genre_preflight as preflight
import registry_funnel

DAY = dt.date(2026, 11, 20)
ARTIST = {"id": "quiet-bands", "name": "QUIET BANDS", "aliases": ["QuietBands"]}
CATALOGUE = {"schemaVersion": 1, "artists": [ARTIST], "events": []}
SOURCE = {"artistId": "quiet-bands", "sourceRole": "artist_official",
          "enabled": True, "url": "https://quiet.example/music"}
SOURCES = {"schema": preflight.SOURCE_SCHEMA, "sources": [SOURCE]}
HTML = ('<script type="application/ld+json">'
        + json.dumps({"@type": "MusicGroup", "name": "QUIET BANDS",
                      "genre": ["Punk", "Hardcore Techno"]})
        + '</script>')


def check(sources=None, catalogue=None, page=HTML, actual=SOURCE["url"],
          robots=lambda url, cache: True):
    return preflight.build(
        sources or SOURCES, catalogue or CATALOGUE, DAY,
        fetch=lambda url, **kwargs: (page, actual), robots=robots, limit=6)


class OfficialArtistGenrePreflightTests(unittest.TestCase):
    def test_verified_profile_record_keeps_provenance_but_not_event_trust(self):
        report = check()
        self.assertEqual(report["artistSourcesEligible"], 1)
        self.assertEqual(report["verifiedArtistCount"], 1)
        self.assertEqual(report["reasonCounts"]["official_artist_genre_verified"], 1)
        item = report["verifiedArtists"][0]
        self.assertEqual(item["genres"], ["Punk"])
        self.assertEqual(item["sourceUrl"], SOURCE["url"])
        self.assertEqual(item["verifiedAt"], DAY.isoformat())
        self.assertFalse(item["eventDateLocationAndLineupProved"])
        self.assertIs(report["publicationAllowed"], False)
        self.assertEqual(report["approvalsProposed"], 0)

    def test_unknown_artist_and_promoter_sources_do_not_get_fetched(self):
        sources = {"schema": preflight.SOURCE_SCHEMA, "sources": [
            {**SOURCE, "artistId": "unlisted"},
            {**SOURCE, "sourceRole": "promoter_official"},
            {**SOURCE, "enabled": False},
        ]}
        report = preflight.build(
            sources, CATALOGUE, DAY, robots=lambda url, cache: True,
            fetch=lambda *a, **k: self.fail("No network allowed"))
        self.assertEqual(report["artistSourcesEligible"], 0)
        self.assertEqual(report["verifiedArtists"], [])

    def test_robots_disallow_is_not_bypassed(self):
        r = preflight.build(
            SOURCES, CATALOGUE, DAY, limit=6,
            robots=lambda url, cache: False,
            fetch=lambda *a, **k: self.fail("Robots must be respected"))
        self.assertEqual(r["verifiedArtistCount"], 0)
        self.assertEqual(r["reasonCounts"], {"robots_disallowed": 1})

    def test_genre_absent_and_redirect_are_quarantined(self):
        for page, actual in (
            ("<h1>QUIET BANDS</h1><p>punk</p>", SOURCE["url"]),
            (HTML, "https://promoter.example/music"),
            (HTML, "https://quiet.example/other"),
            ('<script type="application/ld+json">'
             '{"@type":"MusicGroup","name":"QUIET BANDS","genre":"Jazz"}'
             '</script>', SOURCE["url"]),
        ):
            with self.subTest(page=page[:30], actual=actual):
                r = check(page=page, actual=actual)
                self.assertEqual(r["verifiedArtistCount"], 0)
                self.assertEqual(r["reasonCounts"],
                                 {"profile_not_independently_proven": 1})

    def test_documented_official_direct_description_remains_private(self):
        page = "<title>QUIET BANDS</title><p>QUIET BANDS is a death metal band.</p>"
        report = check(page=page)
        self.assertEqual(report["verifiedArtistCount"], 1)
        fact = report["verifiedArtists"][0]
        self.assertEqual(fact["genres"], ["Death Metal"])
        self.assertEqual(fact["evidenceKind"], "first-party-artist-visible-direct-description")
        self.assertFalse(fact["eventDateLocationAndLineupProved"])
        self.assertFalse(report["publicationAllowed"])
        self.assertEqual(report["approvalsProposed"], 0)
        self.assertEqual(report["reasonCounts"]["direct_description_verified"], 1)
        self.assertEqual(len(preflight.retained_facts(
            report, [SOURCE], [], CATALOGUE, DAY)), 1)
        for bad in (
                page + HTML.replace("Punk", "Jazz"),
                page + HTML.replace("QUIET BANDS", "OTHER GROUP"),
                page.replace("QUIET BANDS is", "OTHER GROUP is"),
                page.replace("death metal band", "band influenced by death metal"),
                page.replace("death metal", "hardcore techno")):
            with self.subTest(bad=bad):
                self.assertEqual(check(page=bad)["verifiedArtistCount"], 0)
        self.assertEqual(check(page=page, actual="https://quiet.example/other")["verifiedArtistCount"], 0)

    def test_private_funnel_counts_verified_artist_without_granting_approval(self):
        pre = check()
        row = {"candidate": {
            "candidateId": "SECRET-ARTIST", "leadArtist": "QuietBands + NEW ACT",
            "date": "2027-05-05", "reviewBucket": "genre_unknown",
            "source": "artist_official_tour",
            "sourceUrl": "https://private.example/secret",
            "venue": "Mystery Park", "city": "Paris", "name": "QuietBands",
            "publicationAllowed": False, "reviewRequired": True,
            "possibleExistingConcert": False,
        }, "status": "pending_review", "stableObservations": 2,
           "identitySignature": "synthetic"}
        registry = {"schema": registry_funnel.REGISTRY_SCHEMA,
                    "items": {"SECRET": row}}
        approvals = {"schema": registry_funnel.APPROVALS_SCHEMA, "approvals": []}
        saved = copy.deepcopy((registry, CATALOGUE, approvals, pre))
        out = registry_funnel.build(
            registry, approvals, CATALOGUE, DAY, artist_preflight=pre)
        report = out["artistGenreKnowledge"]
        self.assertEqual(report["counts"]["officialArtistGenreVerifiedResearchLead"], 1)
        self.assertEqual(report["officialGenreVerifiedDistinctArtists"], 1)
        self.assertEqual(report["counts"]["knownArtistExactMatch"], 1)
        self.assertIs(report["publicationAllowed"], False)
        self.assertEqual(out["publicEventsTotal"], 0)
        self.assertNotIn("SECRET-ARTIST", str(report))
        self.assertNotIn("https://private.example", str(report))
        self.assertEqual((registry, CATALOGUE, approvals, pre), saved)

    def test_bad_or_expired_evidence_cannot_qualify_a_new_artist(self):
        pre = check()
        fake = copy.deepcopy(pre)
        fake["verifiedArtists"][0]["verifiedAt"] = "2025-01-01"
        reg = {"schema": "grossesondes.concert.intake.v1",
               "items": {"item": {
                   "candidate": {"reviewBucket": "genre_unknown",
                                 "date": "2027-01-01",
                                 "leadArtist": "QUIET BANDS"},
                   "status": "pending_review"}}}
        report = knowledge.private_genre_review(reg, CATALOGUE, DAY, fake)
        self.assertNotIn("officialArtistGenreVerifiedResearchLead", report["counts"])
        fake["publicationAllowed"] = True
        with self.assertRaises(ValueError):
            knowledge.private_genre_review(reg, CATALOGUE, DAY, fake)

    def test_rotating_cohorts_accumulate_without_refreshing_old_dates(self):
        other = {"id": "another-band", "name": "Another Band", "aliases": []}
        source = {**SOURCE, "artistId": other["id"],
                  "url": "https://another.example/music"}
        catalogue = {**CATALOGUE, "artists": [ARTIST, other]}
        sources = {**SOURCES, "sources": [SOURCE, source]}
        def fetch(url, **kwargs):
            name = ARTIST["name"] if url == SOURCE["url"] else other["name"]
            return ('<script type="application/ld+json">'
                    + json.dumps({"@type": "MusicGroup", "name": name,
                                  "genre": "Punk"}) + '</script>', url)
        first = preflight.build(sources, catalogue, DAY, limit=1, scan_slot=0,
                                fetch=fetch, robots=lambda *a: True)
        second = preflight.build(sources, catalogue, DAY + dt.timedelta(days=1),
                                 limit=1, scan_slot=0, prior=first,
                                 fetch=fetch, robots=lambda *a: True)
        self.assertEqual(second["verifiedArtistCount"], 2)
        self.assertEqual(second["retainedEvidenceCount"], 1)
        self.assertEqual(second["newlyVerifiedEvidenceCount"], 1)
        self.assertEqual({r["verifiedAt"] for r in second["verifiedArtists"]},
                         {DAY.isoformat(), (DAY + dt.timedelta(days=1)).isoformat()})
        self.assertFalse(second["publicationAllowed"])

    def test_removed_expired_forged_and_rechecked_evidence_not_retained(self):
        prior = check()
        candidates = [SOURCE]
        for bad in (
            {"verifiedAt": "2025-01-01"},
            {"verifiedAt": "2027-01-01"},
            {"publicationAllowed": True},
            {"sourceUrl": "https://other.example/music"},
            {"artistName": "Homonym"},
            {"manifestSourceUrl": "https://other.example/music"},
        ):
            with self.subTest(bad=bad):
                p = copy.deepcopy(prior)
                p["verifiedArtists"][0].update(bad)
                self.assertEqual(preflight.retained_facts(
                    p, candidates, [], CATALOGUE, DAY), [])
        self.assertEqual(preflight.retained_facts(
            prior, [], [], CATALOGUE, DAY), [])
        self.assertEqual(preflight.retained_facts(
            prior, candidates, candidates, CATALOGUE, DAY), [])
        self.assertEqual(preflight.build(
            SOURCES, CATALOGUE, DAY + preflight.PROFILE_REFRESH_AGE, prior=prior,
            robots=lambda *a: False)["verifiedArtists"], [])

    def test_known_artist_is_reused_on_subsequent_cycles_without_refreshing_date(self):
        prior = check()
        for delta in (0, 1, 13):
            for slot in (0, 1, 2):
                result = preflight.build(
                    SOURCES, CATALOGUE, DAY + dt.timedelta(days=delta),
                    prior=prior, scan_slot=slot,
                    robots=lambda *a: self.fail("fresh artist must not be fetched"),
                    fetch=lambda *a, **k: self.fail("fresh artist must not be fetched"))
                self.assertEqual(result["artistSourcesChecked"], 0)
                self.assertEqual(result["artistSourcesReusedWithoutFetch"], 1)
                self.assertEqual(result["verifiedArtists"], prior["verifiedArtists"])
                self.assertFalse(result["publicationAllowed"])

    def test_due_refresh_replaces_observation_and_removed_source_is_forgotten(self):
        prior = check()
        day = DAY + preflight.PROFILE_REFRESH_AGE
        refreshed = preflight.build(
            SOURCES, CATALOGUE, day, prior=prior,
            robots=lambda *a: True,
            fetch=lambda *a, **k: (HTML.replace("Punk", "Black Metal"), SOURCE["url"]))
        self.assertEqual(refreshed["artistSourcesChecked"], 1)
        self.assertEqual(refreshed["verifiedArtists"][0]["verifiedAt"], day.isoformat())
        self.assertEqual(refreshed["verifiedArtists"][0]["genres"], ["Black Metal"])
        removed = preflight.build(
            dict(SOURCES, sources=[dict(SOURCE, enabled=False)]), CATALOGUE, DAY,
            prior=prior, fetch=lambda *a, **k: self.fail("disabled source"))
        self.assertEqual(removed["verifiedArtists"], [])

    def test_legacy_exact_structured_fact_can_be_retained(self):
        prior = check()
        del prior["verifiedArtists"][0]["manifestSourceUrl"]
        retained = preflight.retained_facts(prior, [SOURCE], [], CATALOGUE, DAY)
        self.assertEqual(len(retained), 1)
        self.assertEqual(retained[0]["manifestSourceUrl"], SOURCE["url"])

    def test_invalid_manifest_and_forged_page_host_are_rejected(self):
        with self.assertRaises(ValueError):
            preflight.build({"sources": [SOURCE]}, CATALOGUE, DAY)
        bad = {"schema": preflight.SOURCE_SCHEMA, "sources": [
            {**SOURCE, "url": "http://quiet.example/music"}]}
        self.assertEqual(check(sources=bad)["artistSourcesEligible"], 0)


if __name__ == "__main__":
    unittest.main()
