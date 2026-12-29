"""Licensed historical names are nominations, never admitted artist facts."""
import copy
import datetime as dt
import json
from pathlib import Path
import unittest
from unittest.mock import patch, call

from automation.concerts import licensed_hellfest_nominations as licensed
from automation.concerts.festival_music_encyclopedia import archive_observations, name_key
from scripts import music_targeted_admission_plan as planner
from scripts import music_publisher_registry_git as storage

TODAY = dt.date(2026, 12, 17)
ROOT = Path(__file__).resolve().parents[1]
REVIEW = json.loads((ROOT / storage.LICENSED_HELLFEST_PATH).read_text(encoding="utf-8"))


def baseline():
    return {"schema": 2, "knownFestivals": [
        {"slug": "hellfest", "startDate": "2006-06-23", "endDate": "2006-06-25",
         "source": "https://example.org/historical-programme", "lineup": ["Akercocke", "Baseline Band"]}]}


class LicensedHistoricalNominationsTests(unittest.TestCase):
    def test_exact_artifact_counts_and_held_labels(self):
        rows = licensed.nominations(REVIEW)
        self.assertEqual(sum(len(x["lineup"]) for x in REVIEW["editions"]), 335)
        self.assertEqual([len(x["lineup"]) for x in rows], [61, 76, 82, 100])
        self.assertEqual(len({name_key(n) for x in rows for n in x["lineup"]}), 283)
        names = {n for x in rows for n in x["lineup"]}
        for held in ("Panik / Guns Up", "Today is a Day", "Damnation A.D. (en)", "Squealer (de)"):
            self.assertNotIn(held, names)
        self.assertNotIn("Damnation A.D.", names)  # no guessed replacements
        self.assertTrue(all(x["source"] == licensed.SOURCE and
                            x["performanceVerified"] is False for x in rows))

    def test_changed_artifact_never_authorizes_new_nominations(self):
        for mutate in (
                lambda r: r["editions"][0]["lineup"].append("Unreviewed"),
                lambda r: r.update(attribution="Unknown"),
                lambda r: r.update(publicationAllowed=True),
                lambda r: r["editions"][0].update(performanceVerified=True),
                lambda r: r.update(source="https://example.org/another-revision")):
            data = copy.deepcopy(REVIEW)
            mutate(data)
            with self.assertRaises(ValueError):
                licensed.nominations(data)

    def test_same_edition_retains_both_sources_without_fabrication(self):
        data = dict(baseline(), licensedHistoricalReview=copy.deepcopy(REVIEW))
        before = copy.deepcopy(data)
        observations = list(archive_observations(data, TODAY))
        self.assertEqual(len(observations), 321)
        self.assertEqual({row["source"] for name, row in observations
                          if name == "Akercocke"},
                         {"https://example.org/historical-programme", licensed.SOURCE})
        self.assertEqual({row["source"] for name, row in observations
                          if name == "Baseline Band"},
                         {"https://example.org/historical-programme"})
        self.assertEqual(data, before)
        self.assertTrue(all(row["performanceVerified"] is False for _, row in observations))

    def test_existing_duplicate_edition_guard_is_unchanged(self):
        data = baseline()
        data["knownFestivals"].append(copy.deepcopy(data["knownFestivals"][0]))
        with self.assertRaises(ValueError):
            list(archive_observations(data, TODAY))

    def test_pinned_committed_archive_reads_exact_licensed_path(self):
        old = baseline()
        with patch.object(storage, "blob_at", side_effect=["old", None, None, None, None, None, None, None, None, None, "licensed", None, None, None, None]) as blob, \
                patch.object(storage, "read_blob", side_effect=[old, REVIEW]) as read:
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
        self.assertEqual(read.call_args_list, [call("repo", "old"), call("repo", "licensed")])
        self.assertEqual(merged["knownFestivals"], old["knownFestivals"])
        self.assertEqual(merged["licensedHistoricalReview"], REVIEW)
        self.assertNotIn("licensedHistoricalReview", old)

    def test_current_catalogue_is_unchanged_by_review(self):
        base = json.loads((ROOT / storage.FESTIVAL_HISTORY_PATH).read_text(encoding="utf-8"))
        supplement = json.loads((ROOT / storage.MUSIC_HISTORY_PATH).read_text(encoding="utf-8"))
        archive = planner.merge_archives(base, supplement)
        before = list(archive_observations(archive, TODAY))
        after = list(archive_observations(dict(archive, licensedHistoricalReview=REVIEW), TODAY))
        self.assertEqual(after[:len(before)], before)
        self.assertEqual(len(after) - len(before), 319)
        self.assertFalse(any(row["performanceVerified"] for _, row in after))
