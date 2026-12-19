"""Real-shape private leads and common admissions, entirely offline."""
import datetime as dt
import unittest

from scripts import music_blocked_candidate_coverage as coverage
from test_music_common_name_index import build

DAY = dt.date(2026, 12, 6)


def record(name, *, day="2026-12-10", bucket="genre_unknown", **extra):
    candidate = {"leadArtist":name,"date":day,"reviewBucket":bucket,
                 "publicationAllowed":False,"reviewRequired":True}
    candidate.update(extra)
    return {"status":"pending_review","candidate":candidate}


def run(**rows):
    return coverage.analyze({"schema":"grossesondes.concert.intake.v1","items":rows},
                            build(), today=DAY)


class BlockedCoverageTests(unittest.TestCase):
    def test_existing_admissions_cover_both_musical_buckets(self):
        report, queue = run(a=record("Local Alias"),
                            b=record("Example Band",bucket="genre_tag_review"),
                            c=record("Unknown Band"))
        self.assertEqual(report["musicalBlockerRecords"],3)
        self.assertEqual(report["reviewQueueRecords"],2)
        self.assertEqual(report["byMatchStatus"]["unknown"],1)
        self.assertEqual([x["candidateKey"] for x in queue],["a","b"])
        self.assertFalse(report["eventPublicationAllowed"])
        self.assertTrue(all(x["requiresIndependentEventIdentity"] for x in queue))

    def test_past_cancelled_and_other_buckets_not_queued(self):
        report, queue = run(a=record("Local Band",day="2026-12-05"),
                            b=record("Local Band",cancellationNotice=True),
                            c=record("Local Band",bucket="possible_duplicate"),
                            d=record("Local Band",reviewRequired=False))
        self.assertEqual(report["futurePendingRecords"],3)
        self.assertEqual(report["musicalBlockerRecords"],0)
        self.assertEqual(queue,[])

    def test_generic_titles_do_not_consume_research_queue(self):
        report, queue = run(a=record("OPEN MIC"),b=record("Concert du dimanche"),
                            c=record("Local Band",officialArtistNames=[]),
                            d=record("Local Band",officialArtistNames=["Unknown Band"]))
        self.assertEqual(report["byMatchStatus"]["no_named_artist"],3)
        self.assertEqual(report["distinctResearchNames"],1)
        self.assertEqual(queue,[])

    def test_complete_bill_and_dates_are_preserved(self):
        report, queue = run(later=record("Unknown Band + Local Band",day="2027-01-03"),
                            sooner=record("Unknown Band",day="2026-12-07",
                               officialArtistNames=["Unknown Band","Local Alias"]),
                            duplicate=record("Unknown Band",day="2027-01-03"))
        self.assertEqual([x["candidateKey"] for x in queue],["sooner","later"])
        self.assertEqual(report["researchNamesBlockingMultipleDays"],1)
        self.assertEqual(report["distinctResearchNames"],1)

    def test_folded_only_match_never_queues_as_accepted(self):
        report, queue = run(a=record("Locál Band"))
        self.assertEqual(report["byMatchStatus"]["needs_identity_review"],1)
        self.assertEqual(queue,[])

    def test_published_overlap_is_held_without_hiding_other_venues(self):
        catalogue = {"schemaVersion":1,"events":[{"date":"2026-12-10",
          "status":"confirmed","artistIds":["local"],"venueId":"v",
          "officialUrl":"https://venue.example/show"}],
          "venues":[{"id":"v","city":"Paris","name":"Salle A"}]}
        rows = {"same":record("Local Alias",city="Paris",venue="Salle A"),
                "other":record("Local Band",city="Paris",venue="Salle B"),
                "wrong_day":record("Local Band",day="2026-12-11",
                                  city="Paris",venue="Salle A")}
        report, queue = coverage.analyze(
          {"schema":"grossesondes.concert.intake.v1","items":rows},
          build(), today=DAY,catalogue=catalogue)
        self.assertEqual(report["likelyAlreadyPublishedRecords"],1)
        self.assertEqual(report["reviewQueueRecords"],2)
        self.assertEqual([x["candidateKey"] for x in queue],["other","wrong_day"])

    def test_multiple_sources_grouped_without_discarding_candidate_keys(self):
        report, queue = run(a=record("Local Band",city="Paris",venue="Salle A"),
                            b=record("Local Alias",city="Paris",venue="Salle A"),
                            c=record("Local Band",city="Lyon",venue="Salle A"),
                            d=record("Local Band",city="Paris"))
        self.assertEqual(report["reviewQueueRecords"],4)
        self.assertEqual(report["reviewQueueGroups"],3)
        self.assertEqual(queue[0]["candidateKeys"],["a","b"])
        self.assertEqual(queue[1]["candidateKeys"],["c"])
        self.assertEqual(queue[2]["candidateKeys"],["d"])

    def test_exact_collision_gets_independent_review_without_becoming_a_match(self):
        import json
        from pathlib import Path
        from scripts import music_common_name_index as common
        from scripts.music_publisher_registry_git import LICENSED_HELLFEST_PATH
        from automation.concerts.festival_music_encyclopedia import stable_name_key
        artifact = json.loads((Path(__file__).resolve().parents[1] /
                               LICENSED_HELLFEST_PATH).read_text(encoding="utf-8"))
        name = "Alice in Chains"
        catalogue = {"artists": [{"id": "other", "name": name, "aliases": []}], "events": []}
        idx = common.NameIndex(catalogue, common.historical.empty(), common.single.empty(),
            common.international.empty(), today=DAY, genre_attested=lambda labels: False,
            reviewed_archive={"licensedHistoricalReview": artifact})
        rows = {"one": record(name, city="Paris", venue="A"),
                "two": record(name, city="Paris", venue="A"),
                "folded": record("Alicé in Chains")}
        report, queue = coverage.analyze(
            {"schema": "grossesondes.concert.intake.v1", "items": rows}, idx, today=DAY)
        self.assertEqual(report["byMatchStatus"]["accepted_identity_candidate"], 0)
        self.assertEqual(report["identityDisambiguationRecords"], 2)
        self.assertEqual(len(queue), 2)
        for group in queue:
            self.assertTrue(group["requiresDisambiguation"])
            self.assertEqual(group["acceptedIdentityHints"], [])
            self.assertEqual(group["ambiguousIdentityHints"], ["archive:" + stable_name_key(name)])
            self.assertFalse(group["eventPublicationAllowed"])
