import datetime as dt
import unittest
from automation.concerts.festival_music_encyclopedia import stable_name_key
from scripts.music_historical_admission_audit import audit, reconcile_private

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


    def test_exact_edition_and_source_are_not_wildcard_authority(self):
        from unittest.mock import patch
        from automation.concerts import music_specialized_archive_admissions as registry
        reviewed = row("reviewed", ["Accepted", "Same Source"])
        other_year = row("reviewed", ["Other Year"], startDate="2023-06-01", endDate="2023-06-02")
        other = row("unreviewed", ["Other Festival"])
        # Membership and audit each consume the review stream.
        observation = {"slug":"reviewed", "startDate":"2024-06-01",
                       "endDate":"2024-06-02", "source":"https://example.org/reviewed"}
        with patch.object(registry, "observations", side_effect=lambda *a: iter([("Accepted", observation)])):
            result = audit({"schema":2, "knownFestivals":[reviewed, other_year, other]}, DAY)
        self.assertEqual(result["pendingReasonCounts"], {
            "source_partially_reviewed_label_not_approved": 1,
            "edition_without_review_in_reviewed_festival": 1,
            "festival_without_editorial_archive_review": 1})
        self.assertEqual(sum(result["pendingReasonCounts"].values()), 3)
        self.assertEqual(len(result["editionReviewWork"]), 3)
        self.assertFalse(result["admissionAllowed"])

    def test_private_pending_overlap_is_not_an_admission(self):
        result = audit({"schema":2, "knownFestivals":[row("fest", ["A"])]}, DAY)
        def record(name, **kwargs):
            ident = stable_name_key(name)
            return ident, dict(festivalNameId=ident, publicationAllowed=False,
                               observedNames=[name], **kwargs)
        rows = dict([record("A", archiveObservations=[{}]), record("B", festivalSlugs=["current"]),
                     record("C", universeMembership={"status": "included"})])
        research = {"schema":"grossesondes.music.festival-wikidata-research.v1",
                    "publicationAllowed":False, "approvalsProposed":0, "festivalNames":rows}
        authority = {"schema":"grossesondes.music.admission-authority.v1", "asOf":DAY.isoformat(),
                     "publicationAllowed":False, "approvalsProposed":0,
                     "nameIndex":{"schema":"grossesondes.music.common-name-index.v1",
                                  "publicationAllowed":False, "approvalsProposed":0, "nameBuckets": {
                        "b":[{"source":"international","reference":"Q1"}],
                        "c":[{"source":"festival_name","reference":stable_name_key("C")}]}}}
        report = reconcile_private(result, research, authority)
        self.assertEqual(report["counts"]["pending"], 2)
        self.assertEqual(report["counts"]["membershipIncluded"], 1)
        self.assertEqual(report["counts"]["includedNotInAuthority"], 0)
        self.assertEqual(report["counts"]["pendingReasonCounts"], {
            "current_programme_without_historical_provenance":1,
            "festival_without_editorial_archive_review":1})
        self.assertTrue(next(x for x in report["pending"] if x["reference"] == stable_name_key("B"))["admittedNameOverlap"])
        self.assertFalse(report["admissionAllowed"])
        self.assertNotIn("universeMembership", rows[stable_name_key("B")])

    def test_other_reviewed_source_is_only_edition_coverage(self):
        from unittest.mock import patch
        from automation.concerts import music_specialized_archive_admissions as registry
        seen = {"slug":"fest", "startDate":"2024-06-01", "endDate":"2024-06-02",
                "source":"https://other.example/review"}
        with patch.object(registry, "observations", side_effect=lambda *a: iter([("Accepted Elsewhere", seen)])):
            report = audit({"schema":2, "knownFestivals":[row("fest", ["Other Label"])]}, DAY)
        self.assertEqual(report["pendingReasonCounts"],
                         {"edition_reviewed_other_source_label_not_approved":1})
        self.assertFalse(report["admissionAllowed"])
