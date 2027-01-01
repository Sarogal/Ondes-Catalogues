import datetime as dt
import unittest
from automation.concerts.festival_music_encyclopedia import stable_name_key
from scripts.music_historical_admission_audit import audit

DAY = dt.date(2026, 12, 30)


def row(slug, lineup, **changes):
    return dict({"slug": slug, "startDate": "2024-06-01", "endDate": "2024-06-02",
                 "source": "https://example.org/" + slug, "lineup": lineup}, **changes)


class HistoricalAdmissionAudit(unittest.TestCase):
    def test_deduplicates_without_promoting_unreviewed_names(self):
        archive = {"schema": 2, "knownFestivals": [
            row("fest-a", ["Pending", "PENDING", "Accepted", "TBA"]),
            row("fest-b", ["pending", "Only Here"]),
            row("cancelled", ["Cancelled Band"], cancelled=True),
            row("future", ["Future Act"], startDate="2027-01-01", endDate="2027-01-02")],
            "manualEditorialAdmissions": {
                "schema": "grossesondes.music.manual-editorial-admissions.v1",
                "admissions": {
                    stable_name_key("Accepted"): {"name": "Accepted", "reviewedAt": "2024-01-01",
                                                    "sources": ["https://example.org/accepted"]},
                    stable_name_key("Outside"): {"name": "Outside", "reviewedAt": "2024-01-01",
                                                   "sources": ["https://example.org/outside"]}}}}
        result = audit(archive, DAY)
        self.assertEqual(result["counts"], {"festivals": 2, "historicalReferences": 3,
            "historicalAdmittedReferences": 1, "historicalPendingReferences": 2,
            "editorialReferences": 2, "editorialReferencesOutsideHistory": 1})
        rows = {r["festival"]: r for r in result["festivals"]}
        self.assertEqual(rows["fest-a"]["pendingReferences"], 1)
        self.assertEqual(rows["fest-b"]["pendingReferences"], 2)
        self.assertEqual(rows["fest-a"]["exclusivePendingReferences"], 0)
        self.assertEqual(rows["fest-b"]["exclusivePendingReferences"], 1)
        self.assertEqual(result["reviewPriority"], [
            {"festival":"fest-b", "marginalPendingReferences":2,
             "cumulativePendingReferences":2}])
        pending = {r["reference"]: r for r in result["pending"]}
        self.assertEqual(len(pending[stable_name_key("Pending")]["observations"]), 2)
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["admissionAllowed"])
        self.assertEqual(result["approvalsProposed"], 0)

    def test_actual_reviewed_archive_is_not_mistaken_for_pending(self):
        from test_music_editorial_profiles import archive
        result = audit(archive(), DAY)
        self.assertEqual(result["counts"]["historicalAdmittedReferences"], 1882)
        self.assertEqual(result["counts"]["historicalPendingReferences"], 1)
        self.assertEqual(result["pending"][0]["observedNames"], ["Unreviewed Example"])
        self.assertEqual(result["counts"]["editorialReferencesOutsideHistory"], 4)

    def test_priority_recomputes_marginal_coverage_and_stable_ties(self):
        archive = {"schema":2, "knownFestivals":[
            row("fest-a", ["A", "B", "C"]),
            row("fest-b", ["A", "B", "D"]),
            row("fest-c", ["E", "F"]),
            row("fest-d", ["D", "E"])]}
        expected = [
            {"festival":"fest-a", "marginalPendingReferences":3,
             "cumulativePendingReferences":3},
            {"festival":"fest-c", "marginalPendingReferences":2,
             "cumulativePendingReferences":5},
            {"festival":"fest-b", "marginalPendingReferences":1,
             "cumulativePendingReferences":6},
        ]
        for rows in (archive["knownFestivals"], list(reversed(archive["knownFestivals"]))):
            result = audit({"schema":2, "knownFestivals":rows}, DAY)
            self.assertEqual(result["reviewPriority"], expected)
            self.assertEqual(result["counts"]["historicalPendingReferences"], 6)
            self.assertEqual(result["approvalsProposed"], 0)

    def test_invalid_archive_fails_closed(self):
        with self.assertRaises(ValueError):
            audit(None, DAY)
        with self.assertRaises(ValueError):
            audit({"schema": 9}, DAY)
