"""Offline regression tests for the exact reviewed quarantine artifact."""
import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch, call

from automation.concerts import licensed_motocultor_nominations as gate
from automation.concerts.festival_music_encyclopedia import archive_observations, name_key
from scripts import music_publisher_registry_git as storage
from scripts import music_targeted_admission_plan as planner

ROOT = Path(__file__).resolve().parents[1]
RAW = (ROOT / storage.LICENSED_MOTOCULTOR_PATH).read_bytes()
REVIEW = json.loads(RAW)
TODAY = dt.date(2026, 12, 18)
BASE = {"schema": 2, "knownFestivals": []}


class LicensedMotocultorTests(unittest.TestCase):
    def test_exact_pinned_artifact_and_counts(self):
        self.assertEqual(hashlib.sha256(RAW).hexdigest(), gate.ARTIFACT_SHA256)
        before = copy.deepcopy(REVIEW)
        rows, summary = gate.review_artifact(REVIEW)
        self.assertEqual(tuple(len(r["lineup"]) for r in rows), (98, 109, 106))
        self.assertEqual(summary["rawDistinctNames"], 319)
        self.assertEqual(summary["eligibleDistinctNames"], 309)
        self.assertEqual(summary["eligibleObservations"], 313)
        self.assertEqual(summary["heldDistinctNames"], 10)
        self.assertEqual(summary["heldObservations"], 10)
        self.assertEqual(summary["holdReasons"], {"performance_descriptor": 3,
                         "source_spelling_conflict": 2, "uncertain_punctuation": 5})
        self.assertFalse(summary["publicationAllowed"])
        self.assertEqual(summary["approvalsProposed"], 0)
        self.assertEqual(tuple((r["startDate"], r["endDate"]) for r in rows), gate.DATES)
        self.assertTrue(all(r["performanceVerified"] is False for r in rows))
        self.assertTrue(all(r["source"] == gate.SOURCE for r in rows))
        self.assertEqual(REVIEW, before)

    def test_punctuation_and_ambiguous_source_labels(self):
        rows, _ = gate.review_artifact(REVIEW)
        retained = {n for row in rows for n in row["lineup"]}
        source = {n for row in REVIEW["editions"] for n in row["lineup"]}
        self.assertEqual({name_key(n) for n in source-retained}, set(gate.EDITORIAL_HOLD))
        self.assertTrue({"Hanabie.", "Venom Inc.", "Shy, Low", "PØGØ"} <= retained)
        self.assertFalse({"Wyatt E.", "Aggressive Agricultor", "Deicide (Legion set)"} & retained)
        self.assertIn("Deicide", retained)  # independently listed in 2024

    def test_reject_any_different_quarantine_artifact(self):
        for key, value in (("quarantineRender", False), ("renderFingerprintMatched", True),
                           ("publicationAllowed", True), ("nominalSha256", "0"*64),
                           ("sourceSha256", "0"*64), ("requiresEditorialReview", False)):
            bad = dict(REVIEW, **{key: value})
            with self.assertRaises(ValueError):
                gate.review_artifact(bad)
        bad = copy.deepcopy(REVIEW)
        bad["editions"][0]["lineup"][0] = "Different label"
        with self.assertRaises(ValueError):
            gate.review_artifact(bad)
        for bad in (None, {}, []):
            with self.assertRaises(ValueError):
                gate.review_artifact(bad)

    def test_raw_quarantine_not_a_generic_archive(self):
        with self.assertRaises(ValueError):
            list(archive_observations(REVIEW, TODAY))
        with self.assertRaises(ValueError):
            list(archive_observations({"schema": 2, "knownFestivals": REVIEW["editions"]}, TODAY))

    def test_independent_sources_and_no_performance_proof(self):
        base = {"schema": 2, "knownFestivals": [
            {"slug": "motocultor-festival", "startDate": "2023-08-17",
             "endDate": "2023-08-20", "source": "https://example.org/programme",
             "lineup": ["Hatebreed", "Ordinary Archive Artist"]}]}
        earlier = list(archive_observations(base, TODAY))
        archive = dict(base, licensedMotocultorReview=REVIEW)
        observations = list(archive_observations(archive, TODAY))
        self.assertEqual(observations[:len(earlier)], earlier)
        self.assertEqual(len(observations), 315)
        self.assertEqual({r["source"] for n, r in observations if n == "Hatebreed"},
                         {"https://example.org/programme", gate.SOURCE})
        self.assertTrue(all(r["performanceVerified"] is False for _, r in observations))
        self.assertEqual(list(archive_observations(base, TODAY)), earlier)
        self.assertEqual(len(list(archive_observations(
            dict(BASE, licensedMotocultorReview=REVIEW), dt.date(2024, 1, 1)))), 98)

    def test_pinned_committed_archive_and_tamper_rejection(self):
        with patch.object(storage, "blob_at", side_effect=["base", None, None, None, None, None, None, None, None, None, None, None, None, "moto", None]) as blob, \
                patch.object(storage, "read_blob", side_effect=[BASE, REVIEW]) as read:
            merged = planner.committed_archive("repo", "pinned-main")
        self.assertEqual(blob.call_args_list, [
            call("repo", "pinned-main", path) for path in
            (storage.FESTIVAL_HISTORY_PATH, storage.MUSIC_HISTORY_PATH,
             storage.WACKEN_HISTORICAL_RESEARCH_PATH,
             storage.GRASPOP_HISTORICAL_RESEARCH_PATH,
             storage.SUMMER_BREEZE_HISTORICAL_RESEARCH_PATH,
             storage.BRUTAL_ASSAULT_HISTORICAL_RESEARCH_PATH,
             storage.MARYLAND_DEATHFEST_HISTORICAL_RESEARCH_PATH,
             storage.OBSCENE_EXTREME_HISTORICAL_RESEARCH_PATH,
             storage.PARTY_SAN_HISTORICAL_RESEARCH_PATH,
             storage.MANUAL_EDITORIAL_ADMISSIONS_PATH,
             storage.LICENSED_HELLFEST_PATH, storage.LICENSED_HELLFEST_2010S_PATH,
             storage.LICENSED_HELLFEST_2020S_PATH, storage.LICENSED_MOTOCULTOR_PATH,
             storage.LICENSED_MOTOCULTOR_ANNUAL_PATH)])
        self.assertEqual(read.call_args_list, [call("repo", "base"), call("repo", "moto")])
        self.assertEqual(merged["licensedMotocultorReview"], REVIEW)
        self.assertEqual(BASE, {"schema": 2, "knownFestivals": []})
        with patch.object(storage, "blob_at", side_effect=["base", None, None, None, None, None, None, None, None, None, None, None, None, "moto", None]), \
                patch.object(storage, "read_blob", side_effect=[BASE, {}]):
            with self.assertRaises(ValueError):
                planner.committed_archive("repo", "pinned-main")
