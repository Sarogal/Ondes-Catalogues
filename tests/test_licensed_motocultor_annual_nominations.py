"""Offline regression tests of the exact annual Motocultor research gate."""
import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch, call

from automation.concerts import licensed_motocultor_annual_nominations as gate
from automation.concerts.festival_music_encyclopedia import archive_observations, name_key
from scripts import music_publisher_registry_git as storage
from scripts import music_targeted_admission_plan as planner

ROOT = Path(__file__).resolve().parents[1]
RAW = (ROOT / storage.LICENSED_MOTOCULTOR_ANNUAL_PATH).read_bytes()
REVIEW = json.loads(RAW)
DAILY = json.loads((ROOT / storage.LICENSED_MOTOCULTOR_PATH).read_bytes())
TODAY = dt.date(2026, 12, 18)
BASE = {"schema": 2, "knownFestivals": []}


class AnnualNominationsTests(unittest.TestCase):
    def test_exact_inventory_counts_and_no_authority(self):
        self.assertEqual(hashlib.sha256(RAW).hexdigest(), gate.ARTIFACT_SHA256)
        before = copy.deepcopy(REVIEW)
        rows, summary = gate.review_artifact(REVIEW)
        self.assertEqual(tuple(len(r["lineup"]) for r in rows), gate.EXPECTED_RETAINED)
        self.assertEqual(summary["rawDistinctNames"], 526)
        self.assertEqual(summary["eligibleDistinctNames"], 501)
        self.assertEqual(summary["eligibleObservations"], 619)
        self.assertEqual(summary["heldDistinctNames"], 25)
        self.assertEqual(summary["heldObservations"], 26)
        self.assertEqual(summary["holdReasons"], {"edition_cancellation": 8,
                         "editorial_hold": 12, "source_spelling_conflict": 6})
        self.assertFalse(summary["publicationAllowed"])
        self.assertEqual(summary["approvalsProposed"], 0)
        self.assertTrue(all(r["source"] == gate.SOURCE and r["performanceVerified"] is False
                            and r["coverage"] == "partial" for r in rows))
        self.assertEqual(REVIEW, before)

    def test_edition_specific_holds_do_not_blacklist_other_observations(self):
        rows, _ = gate.review_artifact(REVIEW)
        by_year = {int(r["startDate"][:4]): set(r["lineup"]) for r in rows}
        self.assertNotIn("Eyehategod", by_year[2013])
        self.assertIn("Eyehategod", by_year[2019])
        self.assertEqual(len(by_year[2013]), 43)
        self.assertNotIn("Swashbuckle", by_year[2011])
        self.assertNotIn("Cryptopsy", by_year[2015])
        self.assertIsNone(gate.hold_reason(2026, "Cryptopsy"))
        self.assertIsNone(gate.hold_reason(2026, "Eyehategod"))

    def test_punctuation_and_spelling_conflicts_do_not_rewrite_source(self):
        rows, _ = gate.review_artifact(REVIEW)
        retained = {n for r in rows for n in r["lineup"]}
        self.assertTrue({"Justin(e)", "Entombed A.D.", "ten56.", "Rednekk Rampage",
                         "Gohrgone", "Collaps Machines"} <= retained)
        for year, label in ((2014, "Temple Of Ball"), (2015, "Der Weg Einher Freiheit"),
                            (2017, "The News Roses"), (2017, "Perfecityzen"),
                            (2022, "Exorcine"), (2022, "Natheulband")):
            self.assertEqual(gate.hold_reason(year, label), "source_spelling_conflict")
            self.assertNotIn(label, retained)
        self.assertNotIn("Les 3 Fromages et Karma Zero.", retained)
        self.assertNotIn("Pervert Asshole et Warmachine.", retained)

    def test_every_strike_or_editorial_hold_is_exactly_accounted_for(self):
        rows, _ = gate.review_artifact(REVIEW)
        for row, safe in zip(REVIEW["editions"], rows):
            year = row["year"]
            expected = {name_key(n) for n in row["lineup"] if gate.hold_reason(year, n)}
            actual = {name_key(n) for n in row["lineup"]} - {name_key(n) for n in safe["lineup"]}
            self.assertEqual(actual, expected)
            self.assertTrue(all(name_key(row["lineup"][i]) in actual for i in row["struckOutIndices"]))

    def test_altered_quarantine_artifact_rejected(self):
        for key, value in (("quarantineRender", False), ("renderFingerprintMatched", True),
                           ("publicationAllowed", True), ("nominalSha256", "0"*64),
                           ("sourceSha256", "0"*64), ("requiresEditorialReview", False),
                           ("excludedYears", [2020]), ("editionDatesVerifiedByWorkflow", True)):
            with self.assertRaises(ValueError):
                gate.review_artifact(dict(REVIEW, **{key: value}))
        for key, value in (("lineup", ["Other"]), ("dateSource", "https://example.org"),
                           ("struckOutIndices", []), ("secondaryNotesSha256", "0"*64)):
            bad = copy.deepcopy(REVIEW)
            bad["editions"][3][key] = value
            with self.assertRaises(ValueError):
                gate.review_artifact(bad)

    def test_raw_documentary_preview_not_generic_archive(self):
        for archive in (REVIEW, {"schema": 2, "knownFestivals": REVIEW["editions"]}):
            with self.assertRaises(ValueError):
                list(archive_observations(archive, TODAY))

    def test_annual_and_daily_independent_sources_and_past_only(self):
        base = dict(BASE, licensedMotocultorReview=DAILY)
        earlier = list(archive_observations(base, TODAY))
        archive = dict(base, licensedMotocultorAnnualReview=REVIEW)
        observations = list(archive_observations(archive, TODAY))
        self.assertEqual(observations[:len(earlier)], earlier)
        self.assertEqual(len(observations), 313+619)
        dates = {row["startDate"] for n, row in observations if name_key(n) == "eyehategod"}
        self.assertIn("2019-08-15", dates)
        self.assertNotIn("2013-08-16", dates)
        self.assertTrue(all(row["performanceVerified"] is False for _, row in observations))
        cutoff = list(archive_observations(dict(BASE, licensedMotocultorAnnualReview=REVIEW),
                                          dt.date(2011, 1, 1)))
        self.assertEqual(len(cutoff), 41)

    def test_same_commit_read_and_embedded_archive_rejected(self):
        with patch.object(storage, "blob_at", side_effect=["base", None, None, None, None, None, None, None, None, None, None, None, None, "daily", "annual"]) as blob, \
                patch.object(storage, "read_blob", side_effect=[BASE, DAILY, REVIEW]) as read:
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
        self.assertEqual(read.call_args_list, [call("repo", "base"), call("repo", "daily"), call("repo", "annual")])
        self.assertEqual(merged["licensedMotocultorAnnualReview"], REVIEW)
        self.assertEqual(BASE, {"schema": 2, "knownFestivals": []})
        with patch.object(storage, "blob_at", side_effect=["base", None, None, None, None, None, None, None, None, None, None, None, None, None, "annual"]), \
                patch.object(storage, "read_blob", side_effect=[BASE, {}]):
            with self.assertRaises(ValueError):
                planner.committed_archive("repo", "pinned-main")
        with patch.object(storage, "blob_at", side_effect=["base", None, None, None, None, None, None, None, None, None, None, None, None, None, None]), \
                patch.object(storage, "read_blob", return_value=dict(BASE, licensedMotocultorAnnualReview=REVIEW)):
            with self.assertRaises(ValueError):
                planner.committed_archive("repo", "pinned-main")
