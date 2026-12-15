"""Prove the private visual sidecar makes no new network requests."""
import datetime as dt
import json
import unittest

import music_logo_preflight_reuse as reuse
import artist_genre_preflight as preflight

DAY = dt.date(2026, 12, 15)
URL = "https://band.example.org/music"
SOURCES = {"schema": preflight.SOURCE_SCHEMA, "sources": [
    {"artistId": "band", "sourceRole": "artist_official", "enabled": True, "url": URL}]}
CATALOGUE = {"schemaVersion": 1, "artists": [
    {"id": "band", "name": "Band", "aliases": []}], "events": []}


def html(genre="Punk", logo="/logo.svg"):
    return '<script type="application/ld+json">' + json.dumps(
        {"@type": "MusicGroup", "name": "Band", "genre": genre, "logo": logo}) + '</script>'


class LogoPreflightReuseTests(unittest.TestCase):
    def run_reuse(self, body, prior=None, catalogue=CATALOGUE, sources=SOURCES, allowed=True):
        calls = []
        def fetch(url, **kwargs):
            calls.append(url)
            return body, url
        result = reuse.build(sources, catalogue, DAY, prior=prior,
                             fetch=fetch, robots=lambda url, cache: allowed)
        return result, calls

    def test_exact_same_fetch_and_genre_result(self):
        report, calls = self.run_reuse(html())
        baseline = preflight.build(SOURCES, CATALOGUE, DAY,
            fetch=lambda url, **kwargs: (html(), url), robots=lambda url, cache: True)
        self.assertEqual(calls, [URL])
        self.assertEqual({k: report[k] for k in baseline}, baseline)
        self.assertEqual(report["visualReferenceOutcome"], "refreshed")
        rows = report["visualReferences"]["references"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["imageUrl"], "https://band.example.org/logo.svg")
        self.assertIsNone(rows[0]["sha256"])
        self.assertFalse(report["visualReferences"]["publicationAllowed"])

    def test_outside_genre_not_stored(self):
        report, calls = self.run_reuse(html("Jazz"))
        self.assertEqual(calls, [URL])
        self.assertEqual(report["visualReferences"]["references"], [])
        self.assertEqual(report["verifiedArtistCount"], 0)

    def test_retained_profile_no_refetch_and_keeps_visual_reference(self):
        first, _ = self.run_reuse(html())
        result, calls = self.run_reuse("", prior=first)
        self.assertEqual(calls, [])
        self.assertEqual(result["visualReferences"], first["visualReferences"])
        self.assertEqual(result["visualReferenceCounts"]["observations"], 1)

    def test_source_removal_keeps_history_but_excludes_active_reference(self):
        first, _ = self.run_reuse(html())
        result, calls = self.run_reuse("", prior=first,
            sources={"schema": preflight.SOURCE_SCHEMA, "sources": []})
        self.assertEqual(calls, [])
        self.assertEqual(len(result["visualReferences"]["references"]), 1)
        self.assertEqual(result["visualReferenceCounts"]["observations"], 0)

    def test_robots_disallowed_never_fetches(self):
        report, calls = self.run_reuse(html(), allowed=False)
        self.assertEqual(calls, [])
        self.assertEqual(report["visualReferences"]["references"], [])


if __name__ == "__main__":
    unittest.main()
