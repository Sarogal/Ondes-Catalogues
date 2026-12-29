"""Offline tests of the exact 2020s editorial contract."""
import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch, call
from automation.concerts import licensed_hellfest_2020s_nominations as gate
from automation.concerts.festival_music_encyclopedia import archive_observations, name_key
from scripts import music_publisher_registry_git as storage
from scripts import music_targeted_admission_plan as planner

ROOT = Path(__file__).resolve().parents[1]
RAW = (ROOT / storage.LICENSED_HELLFEST_2020S_PATH).read_bytes()
REVIEW = json.loads(RAW)
EARLY = json.loads((ROOT / storage.LICENSED_HELLFEST_PATH).read_bytes())
LATER = json.loads((ROOT / storage.LICENSED_HELLFEST_2010S_PATH).read_bytes())
TODAY = dt.date(2026, 12, 18)


class Licensed2020sTests(unittest.TestCase):
    def test_language_suffix_and_compound_holds(self):
        for label in ("Example (en)", "Example (de)", "Example (no)"):
            self.assertEqual(gate.hold_reason(label), "language_suffix")
        self.assertEqual(gate.hold_reason("Example / Other"), "compound")

    def test_explicit_holds_do_not_rewrite(self):
        for label in ("Body Count ft. Ice-T", "The Offsprings", "Novelist",
                      "Sun O)))", "Mikkey Dee with Friends", "††† (Crosses)"):
            self.assertEqual(gate.hold_reason(label), "editorial_hold")

    def test_real_name_punctuation_is_not_blanket_rejected(self):
        for label in ("(Dolch)", "Sunn O)))", "Therapy?", "Y&T", "D.R.I.",
                      "16", "1349", "Bruit ≤", "KoЯn"):
            self.assertIsNone(gate.hold_reason(label))

    def test_expected_inventory(self):
        self.assertEqual(sum(gate.EXPECTED), 994)
        self.assertEqual(sum(gate.EXPECTED_RETAINED), 963)
        self.assertEqual(len(gate.ARTIFACT_SHA256), 64)
        self.assertEqual(gate.DATES[:2], (("2022-06-17", "2022-06-19"),
                                          ("2022-06-23", "2022-06-26")))

    def test_unreviewed_artifact_rejected(self):
        for value in (None, {}, {"schema": gate.SCHEMA, "source": gate.SOURCE,
                                 "publicationAllowed": False, "approvalsProposed": 0}):
            with self.assertRaises(ValueError):
                gate.review_artifact(value)

    def test_exact_real_artifact_and_editorial_counts(self):
        self.assertEqual(hashlib.sha256(RAW).hexdigest(), gate.ARTIFACT_SHA256)
        before = copy.deepcopy(REVIEW)
        rows, summary = gate.review_artifact(REVIEW)
        self.assertEqual(summary["rawDistinctNames"], 909)
        self.assertEqual(summary["eligibleDistinctNames"], 878)
        self.assertEqual(summary["eligibleObservations"], 963)
        self.assertEqual(summary["heldDistinctNames"], 31)
        self.assertEqual(summary["heldObservations"], 31)
        self.assertEqual(summary["holdReasons"], {"editorial_hold": 16, "language_suffix": 15})
        self.assertFalse(summary["publicationAllowed"])
        self.assertEqual(summary["approvalsProposed"], 0)
        self.assertEqual(tuple((r["startDate"], r["endDate"]) for r in rows), gate.DATES)
        self.assertTrue(all(not r["performanceVerified"] for r in rows))
        self.assertTrue(all(gate.hold_reason(n) is None for r in rows for n in r["lineup"]))
        self.assertEqual(REVIEW, before)

    def test_three_periods_independent_and_read_only(self):
        archive = {"schema": 2, "knownFestivals": [], "licensedHistoricalReview": EARLY,
                   "licensedHistoricalReview2010s": LATER}
        earlier = list(archive_observations(archive, TODAY))
        archive["licensedHistoricalReview2020s"] = REVIEW
        before = copy.deepcopy(archive)
        observations = list(archive_observations(archive, TODAY))
        self.assertEqual(observations[:len(earlier)], earlier)
        self.assertEqual(len(observations), 2646)
        old_names = {name_key(n) for n, _ in earlier}
        new_names = {name_key(n) for n, _ in observations[len(earlier):]}
        self.assertEqual(len(old_names & new_names), 367)
        self.assertEqual(len(new_names - old_names), 511)
        self.assertEqual(len(old_names | new_names), 1596)
        self.assertEqual({r["source"] for n, r in observations if n == "Agnostic Front"},
                         {EARLY["source"], LATER["source"], gate.SOURCE})
        self.assertTrue(all(r["performanceVerified"] is False for _, r in observations))
        self.assertEqual(archive, before)

    def test_all_artifacts_read_at_same_commit(self):
        base = {"schema": 2, "knownFestivals": []}
        with patch.object(storage, "blob_at", side_effect=["base", None, None, None, None, None, None, None, None, None, "early", "later", "new", None, None]) as blob, \
                patch.object(storage, "read_blob", side_effect=[base, EARLY, LATER, REVIEW]) as read:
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
            call("repo", "base"), call("repo", "early"), call("repo", "later"), call("repo", "new")])
        self.assertEqual(merged["licensedHistoricalReview"], EARLY)
        self.assertEqual(merged["licensedHistoricalReview2010s"], LATER)
        self.assertEqual(merged["licensedHistoricalReview2020s"], REVIEW)
        self.assertEqual(base, {"schema": 2, "knownFestivals": []})

    def test_tampered_newest_artifact_rejected_before_consumers(self):
        bad = copy.deepcopy(REVIEW)
        bad["editions"][0]["lineup"].append("Unreviewed")
        with self.assertRaises(ValueError):
            gate.review_artifact(bad)
        base = {"schema": 2, "knownFestivals": []}
        with patch.object(storage, "blob_at", side_effect=["base", None, None, None, None, None, None, None, None, None, "early", "later", "new", None, None]), \
                patch.object(storage, "read_blob", side_effect=[base, EARLY, LATER, bad]):
            with self.assertRaises(ValueError):
                planner.committed_archive("repo", "pinned-main")
        self.assertEqual(base, {"schema": 2, "knownFestivals": []})
