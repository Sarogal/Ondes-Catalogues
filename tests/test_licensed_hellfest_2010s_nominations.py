"""Synthetic-only tests for the conservative editorial gate."""
import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch, call
from automation.concerts import licensed_hellfest_2010s_nominations as gate
from automation.concerts.festival_music_encyclopedia import archive_observations, name_key
from scripts import music_publisher_registry_git as storage
from scripts import music_targeted_admission_plan as planner

ROOT = Path(__file__).resolve().parents[1]
RAW = (ROOT / storage.LICENSED_HELLFEST_2010S_PATH).read_bytes()
REVIEW = json.loads(RAW)
EARLY = json.loads((ROOT / storage.LICENSED_HELLFEST_PATH).read_bytes())
TODAY = dt.date(2026, 12, 17)


class Licensed2010sTests(unittest.TestCase):
    def test_language_and_compound_holds(self):
        for label in ("Example (en)", "Example (de)", "Example (no)"):
            self.assertEqual(gate.hold_reason(label), "language_suffix")
        self.assertEqual(gate.hold_reason("Example / Other"), "compound")

    def test_explicit_holds_do_not_rewrite(self):
        for label in ("???", "[[D Living Dead!]]", "Redemption Lauréat Voice of Hell",
                      "Body Count ft Ice-T", "Nigthmare"):
            self.assertEqual(gate.hold_reason(label), "editorial_hold")

    def test_real_name_punctuation_is_not_blanket_rejected(self):
        for label in ("Justin(e)", "Sunn O)))", "Y&T", "D.R.I.", "16", "1349",
                      "Demons & Wizards", "KoЯn"):
            self.assertIsNone(gate.hold_reason(label))

    def test_expected_inventory(self):
        self.assertEqual(sum(gate.EXPECTED), 1433)
        self.assertEqual(sum(gate.EXPECTED_RETAINED), 1364)
        self.assertEqual(len(gate.ARTIFACT_SHA256), 64)

    def test_unreviewed_artifact_rejected(self):
        for value in (None, {}, {"schema": gate.SCHEMA, "source": gate.SOURCE,
                                 "publicationAllowed": False, "approvalsProposed": 0}):
            with self.assertRaises(ValueError):
                gate.review_artifact(value)


    def test_exact_real_artifact_and_editorial_counts(self):
        self.assertEqual(hashlib.sha256(RAW).hexdigest(), gate.ARTIFACT_SHA256)
        rows, summary = gate.review_artifact(REVIEW)
        self.assertEqual(summary["eligibleDistinctNames"], 989)
        self.assertEqual(summary["eligibleObservations"], 1364)
        self.assertEqual(summary["heldDistinctNames"], 68)
        self.assertEqual(summary["heldObservations"], 69)
        self.assertEqual(summary["holdReasons"], {"editorial_hold": 16, "language_suffix": 53})
        self.assertEqual(len(rows), 10)
        self.assertTrue(all(not row["performanceVerified"] for row in rows))

    def test_changed_real_artifact_rejected(self):
        bad = copy.deepcopy(REVIEW)
        bad["editions"][0]["lineup"].append("Unreviewed")
        with self.assertRaises(ValueError):
            gate.review_artifact(bad)

    def test_both_decades_retain_independent_sources(self):
        archive = {"schema": 2, "knownFestivals": [], "licensedHistoricalReview": EARLY,
                   "licensedHistoricalReview2010s": REVIEW}
        before = copy.deepcopy(archive)
        observations = list(archive_observations(archive, TODAY))
        self.assertEqual(len(observations), 1683)
        self.assertEqual(len({name_key(n) for n, _ in observations}), 1085)
        self.assertEqual({r["source"] for n, r in observations if n == "Agnostic Front"},
                         {EARLY["source"], gate.SOURCE})
        self.assertTrue(all(r["performanceVerified"] is False for _, r in observations))
        self.assertEqual(archive, before)

    def test_both_artifacts_read_at_same_commit(self):
        base = {"schema": 2, "knownFestivals": []}
        with patch.object(storage, "blob_at", side_effect=["base", None, None, None, None, None, None, None, None, None, "early", "later", None, None, None]) as blob, \
                patch.object(storage, "read_blob", side_effect=[base, EARLY, REVIEW]) as read:
            merged = planner.committed_archive("repo", "pinned-main")
        self.assertEqual(blob.call_args_list, [
            call("repo", "pinned-main", storage.FESTIVAL_HISTORY_PATH),
            call("repo", "pinned-main", storage.MUSIC_HISTORY_PATH),
            call("repo", "pinned-main", storage.WACKEN_HISTORICAL_RESEARCH_PATH),
            call("repo", "pinned-main", storage.GRASPOP_HISTORICAL_RESEARCH_PATH),
            call("repo", "pinned-main", storage.SUMMER_BREEZE_HISTORICAL_RESEARCH_PATH),
            call("repo", "pinned-main", storage.BRUTAL_ASSAULT_HISTORICAL_RESEARCH_PATH),
            call("repo", "pinned-main", storage.MARYLAND_DEATHFEST_HISTORICAL_RESEARCH_PATH),
            call("repo", "pinned-main", storage.OBSCENE_EXTREME_HISTORICAL_RESEARCH_PATH),
            call("repo", "pinned-main", storage.PARTY_SAN_HISTORICAL_RESEARCH_PATH),
            call("repo", "pinned-main", storage.MANUAL_EDITORIAL_ADMISSIONS_PATH),
            call("repo", "pinned-main", storage.LICENSED_HELLFEST_PATH),
            call("repo", "pinned-main", storage.LICENSED_HELLFEST_2010S_PATH),
            call("repo", "pinned-main", storage.LICENSED_HELLFEST_2020S_PATH),
            call("repo", "pinned-main", storage.LICENSED_MOTOCULTOR_PATH),
            call("repo", "pinned-main", storage.LICENSED_MOTOCULTOR_ANNUAL_PATH)])
        self.assertEqual(read.call_args_list, [
            call("repo", "base"), call("repo", "early"), call("repo", "later")])
        self.assertEqual(merged["licensedHistoricalReview"], EARLY)
        self.assertEqual(merged["licensedHistoricalReview2010s"], REVIEW)
        self.assertEqual(base, {"schema": 2, "knownFestivals": []})
