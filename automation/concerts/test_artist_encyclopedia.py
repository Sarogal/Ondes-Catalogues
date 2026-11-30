"""Offline contract tests for the private artist encyclopedia."""
import copy
import datetime as dt
import json
from pathlib import Path
import unittest

import artist_encyclopedia as encyclopedia
import artist_genre_preflight as preflight
import artist_genre_knowledge as knowledge
import open_world_frontier as frontier
import open_world_artist_genre as open_world

DAY = dt.date(2026, 11, 30)
URL = "https://band.example.org/"
CAT = {"schemaVersion": 1, "artists": [
    {"id": "one", "name": "First Band", "aliases": ["First"]},
    {"id": "two", "name": "Second Band", "aliases": []}],
    "events": [{"artistIds": ["one", "two"], "genres": ["Death Metal"], "status": "confirmed"},
               {"artistIds": ["two"], "genres": ["Punk"], "status": "confirmed"}]}
MANIFEST = {"schema": preflight.SOURCE_SCHEMA, "sources": [
    {"artistId": "one", "url": URL, "sourceRole": "artist_official", "enabled": True}]}
OFFICIAL = {"schema": preflight.SCHEMA, "publicationAllowed": False,
            "approvalsProposed": 0, "verifiedArtists": [{
                "schema": knowledge.SCHEMA, "artistId": "one", "artistName": "First Band",
                "sourceUrl": URL, "manifestSourceUrl": URL, "verifiedAt": DAY.isoformat(),
                "genres": ["Black Metal"], "evidenceKind": "first-party-artist-structured-profile",
                "scope": "individual_artist_not_event", "publicationAllowed": False,
                "approvalsProposed": 0, "eventDateLocationAndLineupProved": False}]}


class EncyclopediaTests(unittest.TestCase):
    def test_seed_and_distinct_evidence_scopes(self):
        before = copy.deepcopy((CAT, MANIFEST, OFFICIAL))
        report = encyclopedia.build(CAT, MANIFEST, DAY, official=OFFICIAL)
        first, second = report["artists"]["one"], report["artists"]["two"]
        self.assertEqual(first["individualGenreEvidence"][0]["genres"], ["Black Metal"])
        self.assertEqual(first["singleArtistEventGenreHints"], [])
        self.assertEqual(second["individualGenreEvidence"], [])
        self.assertEqual(second["singleArtistEventGenreHints"], ["Punk"])
        self.assertFalse(report["publicationAllowed"])
        self.assertEqual((CAT, MANIFEST, OFFICIAL), before)

    def test_archive_survives_without_events_and_retirement_removes_active_proof(self):
        old = encyclopedia.build(CAT, MANIFEST, DAY, official=OFFICIAL)
        day = DAY + dt.timedelta(days=1)
        empty = dict(CAT, events=[])
        next_report = encyclopedia.build(empty, MANIFEST, day, official=OFFICIAL, prior=old)
        self.assertEqual(next_report["artists"]["one"]["firstSeen"], DAY.isoformat())
        self.assertEqual(next_report["artists"]["one"]["individualGenreEvidence"][0]["verifiedAt"],
                         DAY.isoformat())
        removed = dict(empty, artists=[CAT["artists"][1]], retiredArtistIds=["one"])
        report = encyclopedia.build(removed, MANIFEST, day, official=OFFICIAL, prior=old)
        self.assertEqual(report["artists"]["one"]["status"], "retired")
        self.assertEqual(report["artists"]["one"]["individualGenreEvidence"], [])
        self.assertEqual(report["artists"]["one"]["officialSourceUrls"], [])

    def test_homonyms_unverified_and_expired_facts_do_not_become_official(self):
        same = dict(CAT, artists=CAT["artists"] + [
            {"id": "three", "name": "First Band", "aliases": []}])
        report = encyclopedia.build(same, MANIFEST, DAY, official=OFFICIAL)
        self.assertEqual(report["counts"]["withVerifiedIndividualGenres"], 0)
        facts = {}
        for i, url in enumerate((URL, "https://other.example.org/")):
            facts[str(i)] = {"artistName": "First Band", "sourceUrl": url,
                "genreEvidenceUrl": url, "genres": ["Punk"],
                "identityKey": frontier.identity("artist", "First Band"),
                "firstVerifiedAt": DAY.isoformat(), "lastVerifiedAt": DAY.isoformat(),
                "evidenceKind": "unverified-origin-artist-structured-profile",
                "officialDomainVerified": False, "publicationAllowed": False,
                "eventDateLocationAndLineupProved": False}
        unverified = {"schema": open_world.SCHEMA, "publicationAllowed": False,
                      "approvalsProposed": 0, "facts": facts}
        report = encyclopedia.build(CAT, MANIFEST, DAY + dt.timedelta(days=61),
                                    official=OFFICIAL, unverified=unverified)
        self.assertEqual(report["counts"]["withVerifiedIndividualGenres"], 0)
        self.assertEqual(len(report["unresolvedProfiles"]), 2)
        self.assertFalse(any(row["fresh"] for row in report["unresolvedProfiles"].values()))

    def test_real_catalogue_is_covered_without_network(self):
        root = Path(__file__).resolve().parents[2]
        cat = json.loads((root / "docs/grossesondes/concerts.json").read_text("utf-8"))
        sources = json.loads((root / "automation/concerts/artist-tour-sources.json").read_text("utf-8"))
        report = encyclopedia.build(cat, sources, DAY)
        self.assertEqual(set(report["artists"]), {a["id"] for a in cat["artists"]})
        self.assertEqual(report["counts"]["catalogueIdentities"], len(cat["artists"]))
        self.assertEqual(report["counts"]["withVerifiedIndividualGenres"], 0)


if __name__ == "__main__":
    unittest.main()
