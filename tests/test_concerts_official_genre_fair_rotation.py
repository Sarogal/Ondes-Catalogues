"""Bounded, fair, no-trust admission review for named official music bills.

Genre on discovery is strictly a SCHEDULING HINT. An unrelated HTML page,
an ambiguous date or a forged source still fails independent verification.
"""
from __future__ import annotations
import datetime as dt
import unittest
from unittest import mock

from automation.concerts import dynamic_osm_official_proposals as pipeline

TODAY = dt.date(2026, 11, 23)
BEFORE = {"schema": "grossesondes.concert.approvals.v1", "approvals": []}
CATALOGUE = {"schemaVersion": 1, "venues": [], "artists": [], "events": []}


def row(label, index, kind="genre_unknown"):
    source = ("agenda_officiel_openagenda" if label == "oa"
              else "agenda_officiel_structuré")
    c = {"candidateId": f"{label}-{index:03d}", "source": source,
         "reviewBucket": kind}
    if label == "oa":
        c.update(openAgendaUid=123, openAgendaEventUid=index + 1)
    return (f"https://source.example/{label}/{index:03d}/",
            "2027-06-01", f"official-room-{index % 13}", c)


class FairGenreReviewSlots(unittest.TestCase):
    def run_day(self, queue, day, slot):
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose",
                               side_effect=ValueError("Independent recheck failed")):
            output, diagnostics = pipeline.build(
                {}, CATALOGUE, BEFORE, day, slot=slot, limit=12)
        self.assertEqual(output, BEFORE)
        self.assertEqual(diagnostics["examined"], 12)
        self.assertEqual(len({r["candidateId"]
                              for r in diagnostics["candidateChecks"]}), 12)
        self.assertEqual(diagnostics["privateApprovalApplied"], False)
        self.assertEqual(diagnostics["publicationAllowed"], False)
        return diagnostics

    def test_admissions_share_the_existing_budget_and_never_approve(self):
        queue = [row("unknown", i) for i in range(40)]
        for item in queue[-8:]:
            item[3]["leadArtist"] = "Unknown + Archive Band"
        refs = [{"source": "festival_name", "reference": "archive-id"}]
        index = {"schema": "grossesondes.music.common-name-index.v1",
                 "publicationAllowed": False, "approvalsProposed": 0,
                 "nameBuckets": {"archive band": refs}}
        review = {"eventPublicationAllowed": False, "reviewedLinks": {}}
        audit = {"schema": "grossesondes.music.admission-authority.v1",
                 "asOf": TODAY.isoformat(), "publicationAllowed": False,
                 "approvalsProposed": 0, "nameIndex": index, "identityReview": review}
        profiles = {"schema": "grossesondes.music.active-profiles.v1",
                    "asOf": TODAY.isoformat(), "publicationAllowed": False,
                    "eventPublicationAllowed": False, "admissionAudit": audit}
        doc = {"schema": "grossesondes.concert.artist-encyclopedia.v1",
               "asOf": TODAY.isoformat(), "publicationAllowed": False,
               "approvalsProposed": 0, "commonProfiles": profiles,
               "commonProfilesOutcome": "refreshed"}
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=ValueError("venue mismatch")):
            out, report = pipeline.build({}, CATALOGUE, BEFORE, TODAY, limit=12,
                                         encyclopedia=doc)
            self.assertEqual(out, BEFORE)
            self.assertEqual(report["examined"], 12)
            self.assertEqual(report["admittedNameLeadsEligible"], 8)
            self.assertEqual(report["admittedNamePriorityExamined"], 3)
            self.assertEqual(report["admittedNameOutcomes"],
                             {"venue mismatch": report["admittedNameLeadsExamined"]})
            _, second = pipeline.build({}, CATALOGUE, BEFORE, TODAY, limit=12,
                                       prior=report, encyclopedia=doc)
            self.assertFalse(set(report["recentReviewKeys"]) &
                             set(second["recentReviewKeys"][-12:]))
        leads = pipeline._admission_leads
        self.assertFalse(leads(queue, doc, TODAY + dt.timedelta(days=1)))
        self.assertFalse(leads(queue, dict(doc, commonProfilesOutcome="held"), TODAY))
        self.assertFalse(leads(queue, dict(doc, commonProfiles={"nameIndex": index}), TODAY))
        refs.append({"source": "concert", "reference": "other"})
        self.assertFalse(leads(queue, doc, TODAY))
        review["reviewedLinks"]["archive band"] = {"references": list(refs)}
        self.assertEqual(len(leads(queue, doc, TODAY)), 8)
        refs.append({"source": "international", "reference": "Q1"})
        self.assertFalse(leads(queue, doc, TODAY))

    def test_individual_genre_hints_prioritize_unseen_without_granting_approval(self):
        queue = [row("unknown", i) for i in range(40)]
        catalogue = {**CATALOGUE, "artists": [
            {"id": "example-act", "name": "Example Act", "aliases": []}]}
        fact = {
            "schema": pipeline.artist_knowledge.SCHEMA,
            "artistId": "example-act", "artistName": "Example Act",
            "verifiedAt": TODAY.isoformat(), "scope": "individual_artist_not_event",
            "evidenceKind": "first-party-artist-structured-profile",
            "sourceUrl": "https://artist-fixture.example.com/bio/",
            "genres": ["Death Metal"], "publicationAllowed": False,
            "approvalsProposed": 0, "eventDateLocationAndLineupProved": False,
        }
        evidence = {"schema": "grossesondes.concert.artist-genre-source-preflight.v1",
                    "publicationAllowed": False, "approvalsProposed": 0,
                    "verifiedArtists": [fact]}
        for item in queue[-8:]:
            item[3]["leadArtist"] = "Example Act"
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose",
                               side_effect=ValueError("Independent proof missing")):
            out, first = pipeline.build({}, catalogue, BEFORE, TODAY,
                                       limit=12, artist_evidence=evidence)
            self.assertEqual(first["individualGenreResearchLeadsEligible"], 8)
            self.assertEqual(first["individualGenreResearchPriorityExamined"], 3)
            self.assertEqual(first["examined"], 12)
            self.assertEqual(out, BEFORE)
            self.assertFalse(first["publicationAllowed"])
            _, second = pipeline.build({}, catalogue, BEFORE, TODAY,
                                       limit=12, artist_evidence=evidence,
                                       prior=first)
            self.assertFalse({c["candidateId"] for c in first["candidateChecks"]}
                             & {c["candidateId"] for c in second["candidateChecks"]})
        for invalid in ({**fact, "artistId": "wrong"},
                        {**fact, "verifiedAt": "2025-01-01"},
                        {**fact, "genres": ["Hardcore Techno"]},
                        {**fact, "sourceUrl": "https://artist.example/bio/"},
                        {**fact, "publicationAllowed": True}):
            self.assertEqual(pipeline._individual_genre_leads(
                queue, catalogue, TODAY, {**evidence, "verifiedArtists": [invalid]}),
                set())
        ambiguous = {**catalogue, "artists": catalogue["artists"] + [
            {"id": "other", "name": "Example Act", "aliases": []}]}
        self.assertEqual(pipeline._individual_genre_leads(
            queue, ambiguous, TODAY, evidence), set())

    def test_direct_official_description_reopens_review_once_without_approval(self):
        queue = [row("unknown", i) for i in range(40)]
        for item in queue[-5:]:
            item[3]["leadArtist"] = "Example Act"
        catalogue = {**CATALOGUE, "artists": [
            {"id": "example-act", "name": "Example Act", "aliases": []}]}
        fact = {
            "schema": pipeline.artist_knowledge.SCHEMA,
            "artistId": "example-act", "artistName": "Example Act",
            "verifiedAt": TODAY.isoformat(), "scope": "individual_artist_not_event",
            "evidenceKind": "first-party-artist-visible-direct-description",
            "sourceUrl": "https://artist-fixture.example.com/",
            "genres": ["Death Metal"], "publicationAllowed": False,
            "approvalsProposed": 0, "eventDateLocationAndLineupProved": False,
        }
        evidence = {"schema": "grossesondes.concert.artist-genre-source-preflight.v1",
                    "publicationAllowed": False, "approvalsProposed": 0,
                    "verifiedArtists": [fact]}
        keys = [pipeline._review_key(r) for r in queue]
        prior = {"schema": pipeline.SCHEMA, "publicationAllowed": False,
                 "privateApprovalApplied": False, "recentReviewKeys": keys,
                 "researchHintMemory": {key: 1 for key in keys[-5:]}}
        for invalid in (
                {**fact, "evidenceKind": "unverified-origin-artist-visible-direct-description"},
                {**fact, "artistId": "other"},
                {**fact, "verifiedAt": "2025-01-01"},
                {**fact, "eventDateLocationAndLineupProved": True},
                {**fact, "publicationAllowed": True}):
            self.assertEqual(pipeline._individual_genre_leads(
                queue, catalogue, TODAY, {**evidence, "verifiedArtists": [invalid]}),
                set())
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose",
                               side_effect=ValueError("Independent proof missing")):
            out, first = pipeline.build({}, catalogue, BEFORE, TODAY,
                                        limit=12, prior=prior, artist_evidence=evidence)
            self.assertEqual(first["individualGenreResearchLeadsEligible"], 5)
            self.assertEqual(first["newResearchHintRevisitDue"], 5)
            self.assertEqual(first["newResearchHintRevisitExamined"], 3)
            self.assertEqual(first["examined"], 12)
            self.assertEqual(out, BEFORE)
            self.assertFalse(first["publicationAllowed"])
            out, second = pipeline.build({}, catalogue, BEFORE, TODAY,
                                         limit=12, prior=first, artist_evidence=evidence)
            self.assertEqual(second["newResearchHintRevisitDue"], 2)
            self.assertEqual(second["newResearchHintRevisitExamined"], 2)
            out, third = pipeline.build({}, catalogue, BEFORE, TODAY,
                                        limit=12, prior=second, artist_evidence=evidence)
            self.assertEqual(third["newResearchHintRevisitDue"], 0)
            self.assertEqual(out, BEFORE)

    def test_new_hint_reopens_already_reviewed_candidates_once(self):
        queue = [row("unknown", i) for i in range(40)]
        for item in queue[-5:]:
            item[3]["leadArtist"] = "Example Act"
        catalogue = {**CATALOGUE, "artists": [
            {"id": "example-act", "name": "Example Act", "aliases": []}],
            "events": [{"artistIds": ["example-act"], "genres": ["Death Metal"],
                        "status": "confirmed"}]}
        prior = {"schema": pipeline.SCHEMA, "publicationAllowed": False,
                 "privateApprovalApplied": False,
                 "recentReviewKeys": [pipeline._review_key(r) for r in queue]}
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose",
                               side_effect=ValueError("Independent proof missing")):
            out, first = pipeline.build({}, catalogue, BEFORE, TODAY,
                                        limit=12, prior=prior)
            self.assertEqual(first["newResearchHintRevisitDue"], 5)
            self.assertEqual(first["newResearchHintRevisitExamined"], 3)
            self.assertEqual(first["catalogueGenreResearchPriorityExamined"], 3)
            self.assertEqual(first["examined"], 12)
            self.assertEqual(out, BEFORE)
            self.assertFalse(first["publicationAllowed"])
            _, second = pipeline.build({}, catalogue, BEFORE, TODAY,
                                        limit=12, prior=first)
            self.assertEqual(second["newResearchHintRevisitDue"], 2)
            self.assertEqual(second["newResearchHintRevisitExamined"], 2)
            _, third = pipeline.build({}, catalogue, BEFORE, TODAY,
                                       limit=12, prior=second)
            self.assertEqual(third["newResearchHintRevisitDue"], 0)
            self.assertEqual(third["catalogueGenreResearchPriorityExamined"], 0)

    def test_research_revisit_preserves_first_reviews_and_stronger_retry(self):
        queue = [row("unknown", i) for i in range(12)]
        keys = [pipeline._review_key(r) for r in queue]
        recency = {key: i for i, key in enumerate(keys[3:])}
        levels = {keys[-1]: 2, keys[-2]: 1}
        memory = {keys[-1]: 1, keys[-2]: 1}
        window, priority, due = pipeline._revisit_new_research_hints(
            queue[:8], queue, recency, levels, memory, set(), {keys[7]}, 2)
        self.assertEqual(due, {keys[-1]})
        self.assertEqual(priority, due)
        checked = {pipeline._review_key(r) for r in window}
        self.assertTrue(set(keys[:3] + [keys[7], keys[-1]]) <= checked)
        self.assertEqual(len(window), 8)

    def test_catalogue_event_clues_fill_only_unused_research_quota(self):
        queue = [row("unknown", i) for i in range(40)]
        for item in queue[-8:]:
            item[3]["leadArtist"] = "Example Act"
        event = {"artistIds": ["example-act"], "genres": ["Death Metal"],
                 "status": "confirmed"}
        catalogue = {**CATALOGUE, "artists": [
            {"id": "example-act", "name": "Example Act", "aliases": []}],
            "events": [event]}
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose",
                               side_effect=ValueError("Independent proof missing")):
            out, report = pipeline.build({}, catalogue, BEFORE, TODAY, limit=12)
            self.assertEqual(report["catalogueGenreResearchLeadsEligible"], 8)
            self.assertEqual(report["catalogueGenreResearchPriorityExamined"], 3)
            self.assertEqual(report["individualGenreResearchPriorityExamined"], 0)
            self.assertEqual(report["examined"], 12)
            self.assertEqual(out, BEFORE)
            self.assertFalse(report["publicationAllowed"])
            self.assertFalse(report["privateApprovalApplied"])
            _, second = pipeline.build({}, catalogue, BEFORE, TODAY,
                                       limit=12, prior=report)
            self.assertFalse({c["candidateId"] for c in report["candidateChecks"]}
                             & {c["candidateId"] for c in second["candidateChecks"]})
        for invalid in ({**event, "artistIds": ["example-act", "other"]},
                        {**event, "genres": ["Hardcore Techno"]},
                        {**event, "status": "cancelled"}):
            self.assertEqual(pipeline._catalogue_genre_research_leads(
                queue, {**catalogue, "events": [invalid]}), set())
        ambiguous = {**catalogue, "artists": catalogue["artists"] + [
            {"id": "other", "name": "Example Act", "aliases": []}]}
        self.assertEqual(pipeline._catalogue_genre_research_leads(
            queue, ambiguous), set())

    def test_tagged_official_bills_get_two_checks_without_starving_unknown(self):
        # Two of 12 probes favour real event-level genres, not specific bands,
        # rooms, URLs or known artists. Ten remain open to any other source.
        queue = ([row("tag", x, "genre_tag_review") for x in range(6)] +
                 [row("unknown", x) for x in range(50)])
        seen_tagged, seen_unknown = set(), set()
        for slot in (0, 1, 2):
            report = self.run_day(queue, TODAY, slot)
            self.assertEqual(report["openAgendaExamined"], 0)
            self.assertEqual(report["officialGenreTaggedExamined"], 2)
            self.assertEqual(report["otherOfficialExamined"], 12)
            for checked in report["candidateChecks"]:
                (seen_tagged if checked["candidateId"].startswith("tag")
                 else seen_unknown).add(checked["candidateId"])
        self.assertEqual(len(seen_tagged), 6)
        self.assertEqual(len(seen_unknown), 30)
        for slot in range(3, 6):
            report = self.run_day(queue, TODAY + dt.timedelta(days=slot // 3),
                                  slot % 3)
            seen_unknown.update(check["candidateId"]
                                for check in report["candidateChecks"]
                                if check["candidateId"].startswith("unknown"))
        self.assertEqual(len(seen_unknown), 50)

    def test_mixed_openagenda_tagged_and_unknown_keep_all_lanes(self):
        queue = ([row("oa", i) for i in range(50)] +
                 [row("tag", i, "genre_tag_review") for i in range(10)] +
                 [row("unknown", i) for i in range(80)])
        seen = set()
        for tick in range(18):
            d = TODAY + dt.timedelta(days=tick // 3)
            report = self.run_day(queue, d, tick % 3)
            self.assertEqual(report["openAgendaExamined"], 4)
            self.assertEqual(report["officialGenreTaggedExamined"], 2)
            self.assertEqual(report["otherOfficialExamined"], 8)
            seen.update(x["candidateId"] for x in report["candidateChecks"])
        self.assertEqual(len(seen), 140)

    def test_tagged_only_does_not_leave_unused_capacity(self):
        tagged = [row("tag", i, "genre_tag_review") for i in range(30)]
        report = self.run_day(tagged, TODAY, 2)
        self.assertEqual(report["officialGenreTaggedExamined"], 12)
        self.assertEqual(report["otherOfficialExamined"], 12)

    def test_repeated_same_slot_advances_all_lanes_with_private_memory(self):
        queue = ([row("oa", i) for i in range(12)] +
                 [row("tag", i, "genre_tag_review") for i in range(12)] +
                 [row("unknown", i) for i in range(36)])
        prior = None
        seen = set()
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=ValueError("Held")):
            for cycle in range(3):
                out, report = pipeline.build({}, CATALOGUE, BEFORE, TODAY,
                                             slot=0, limit=16, prior=prior)
                ids = {c["candidateId"] for c in report["candidateChecks"]}
                self.assertEqual(len(ids), 16)
                self.assertFalse(seen & ids)
                self.assertEqual(report["firstReviewInMemory"], 16)
                self.assertEqual(report["previouslyReviewed"], 0)
                self.assertEqual(report["openAgendaExamined"], 3)
                self.assertEqual(report["officialGenreTaggedExamined"], 4)
                self.assertEqual(out, BEFORE)
                seen.update(ids)
                prior = report
            self.assertEqual(len(prior["recentReviewKeys"]), 48)
            _, report = pipeline.build({}, CATALOGUE, BEFORE, TODAY,
                                        slot=0, limit=16, prior=prior)
            self.assertGreater(report["previouslyReviewed"], 0)
            self.assertEqual(len(set(report["recentReviewKeys"])),
                             len(report["recentReviewKeys"]))

    def test_double_budget_keeps_lanes_and_advances_same_slot(self):
        queue = ([row("oa", i) for i in range(24)] +
                 [row("tag", i, "genre_tag_review") for i in range(24)] +
                 [row("unknown", i) for i in range(72)])
        prior = None
        seen = set()
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=ValueError("Held")):
            for _ in range(3):
                out, report = pipeline.build({}, CATALOGUE, BEFORE, TODAY,
                                             slot=0, limit=32, prior=prior)
                ids = {c["candidateId"] for c in report["candidateChecks"]}
                self.assertEqual(len(ids), 32)
                self.assertFalse(seen & ids)
                self.assertEqual(report["reviewBudget"], 32)
                self.assertEqual(report["firstReviewInMemory"], 32)
                self.assertEqual(report["previouslyReviewed"], 0)
                self.assertEqual(report["openAgendaExamined"], 6)
                self.assertEqual(report["officialGenreTaggedExamined"], 8)
                self.assertEqual(out, BEFORE)
                self.assertFalse(report["publicationAllowed"])
                seen.update(ids)
                prior = report
            self.assertEqual(len(seen), 96)
            self.assertEqual(len(prior["recentReviewKeys"]), 96)
            with self.assertRaises(ValueError):
                pipeline.build({}, CATALOGUE, BEFORE, TODAY, slot=0, limit=65)

    def test_expanded_budget_and_time_deferred_rows_keep_original_recency(self):
        queue = ([row("oa", i) for i in range(24)] +
                 [row("tag", i, "genre_tag_review") for i in range(24)] +
                 [row("unknown", i) for i in range(72)])
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=ValueError("Held")):
            _, complete = pipeline.build({}, CATALOGUE, BEFORE, TODAY, limit=64)
            self.assertEqual(complete["examined"], 64)
            self.assertEqual(complete["officialGenreTaggedExamined"], 16)
            self.assertEqual(complete["reviewDeferredByTimeBudget"], 0)
            with mock.patch.object(pipeline.time, "monotonic",
                                   side_effect=[0, 0, 1, 2, 3, 3]):
                _, partial = pipeline.build({}, CATALOGUE, BEFORE, TODAY,
                                            limit=64, max_seconds=3)
            self.assertEqual(partial["examined"], 3)
            self.assertEqual(partial["reviewDeferredByTimeBudget"], 61)
            self.assertEqual(len(partial["recentReviewKeys"]), 3)
            self.assertEqual(len(partial["candidateChecks"]), 3)
            self.assertEqual(partial["firstReviewInMemory"], 3)
            _, next_report = pipeline.build({}, CATALOGUE, BEFORE, TODAY,
                                            limit=64, prior=partial)
            ids = {c["candidateId"] for c in partial["candidateChecks"]}
            self.assertFalse(ids & {c["candidateId"] for c in next_report["candidateChecks"]})
            self.assertEqual(next_report["examined"], 64)
            self.assertFalse(next_report["publicationAllowed"])
            for bad in (0, 241, True):
                with self.assertRaises(ValueError):
                    pipeline.build({}, CATALOGUE, BEFORE, TODAY, max_seconds=bad)

    def test_seen_priority_lanes_spill_into_unseen_general_queue(self):
        queue = ([row("oa", i) for i in range(2)] +
                 [row("tag", i, "genre_tag_review") for i in range(4)] +
                 [row("unknown", i) for i in range(122)])
        prior = None
        seen = set()
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=ValueError("Held")):
            for cycle in range(4):
                _, report = pipeline.build({}, CATALOGUE, BEFORE, TODAY,
                                           slot=0, limit=32, prior=prior)
                ids = {c["candidateId"] for c in report["candidateChecks"]}
                self.assertEqual(len(ids), 32)
                self.assertFalse(seen & ids)
                self.assertEqual(report["firstReviewInMemory"], 32)
                self.assertEqual(report["previouslyReviewed"], 0)
                seen.update(ids)
                prior = report
            self.assertEqual(len(seen), 128)
            self.assertEqual(len(prior["recentReviewKeys"]), 128)
            _, report = pipeline.build({}, CATALOGUE, BEFORE, TODAY,
                                       slot=0, limit=32, prior=prior)
            self.assertEqual(report["previouslyReviewed"], 32)
            self.assertGreater(report["openAgendaExamined"], 0)
            self.assertGreater(report["officialGenreTaggedExamined"], 0)
            self.assertFalse(report["publicationAllowed"])

    def test_malformed_legacy_review_history_is_only_advisory(self):
        queue = [row("unknown", i) for i in range(40)]
        header = {"schema": pipeline.SCHEMA, "publicationAllowed": False,
                  "privateApprovalApplied": False}
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=ValueError("Held")):
            for checks in (None, 3, [{"candidateId": [], "date": {}, "venueId": "x"}]):
                _, report = pipeline.build({}, CATALOGUE, BEFORE, TODAY,
                                           slot=0, prior={**header, "candidateChecks": checks})
                self.assertEqual(report["examined"], 16)
                self.assertEqual(report["firstReviewInMemory"], 16)

    def test_real_extractor_fingerprint_and_post_merge_trigger_cover_same_files(self):
        import fnmatch
        import re
        import tempfile
        from pathlib import Path

        paths = pipeline.EXTRACTOR_FILES
        actual = pipeline._extractor_revision()
        self.assertTrue(pipeline._valid_revision(actual))
        self.assertEqual(actual, pipeline._extractor_revision())
        workflow = (pipeline.ROOT / ".github/workflows/"
                    "grossesondes-concerts-private-intake-on-public-runners.yml").read_text(
                        encoding="utf-8")
        push = workflow.split("  workflow_dispatch:", 1)[0]
        patterns = re.findall(r"^\s+- '([^']+)'$", push, re.MULTILINE)
        for path in paths:
            with self.subTest(path=path):
                self.assertTrue((pipeline.ROOT / path).is_file())
                self.assertTrue(any(fnmatch.fnmatchcase(path, p) for p in patterns))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for path in paths:
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"fixture source")
            with mock.patch.object(pipeline, "ROOT", root):
                initial = pipeline._extractor_revision()
                self.assertTrue(pipeline._valid_revision(initial))
                (root / "unrelated-radio-catalogue.json").write_text("{}", encoding="utf-8")
                self.assertEqual(initial, pipeline._extractor_revision())
                (root / paths[0]).write_bytes(b"changed extractor")
                self.assertNotEqual(initial, pipeline._extractor_revision())
                (root / paths[0]).unlink()
                self.assertIsNone(pipeline._extractor_revision())

    def test_extractor_revision_retries_are_bounded_and_keep_other_lanes(self):
        queue = ([row("oa", i) for i in range(24)] +
                 [row("tag", i, "genre_tag_review") for i in range(24)] +
                 [row("unknown", i) for i in range(72)])
        old, new = "a" * 64, "b" * 64
        reason = next(iter(pipeline._EXTRACTION_REASONS))
        def fail(row, *args, **kwargs):
            raise ValueError(reason if row[3]["source"] != "agenda_officiel_openagenda"
                             else "Other source failure")
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=fail), \
             mock.patch.object(pipeline, "_extractor_revision", return_value=old):
            _, first = pipeline.build({}, CATALOGUE, BEFORE, TODAY, slot=0, limit=32)
            _, same = pipeline.build({}, CATALOGUE, BEFORE, TODAY, slot=0,
                                     limit=32, prior=first)
        self.assertEqual(len(first["extractionRetryMemory"]), 26)
        self.assertEqual(same["changedExtractorPriorityChecks"], 0)
        self.assertEqual(same["changedExtractorRetryPendingBefore"], 0)
        self.assertEqual(same["firstReviewInMemory"], 32)
        old_ids = {c["candidateId"] for c in first["candidateChecks"]}
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=fail), \
             mock.patch.object(pipeline, "_extractor_revision", return_value=new):
            out, retry = pipeline.build({}, CATALOGUE, BEFORE, TODAY, slot=0,
                                        limit=32, prior=first)
            self.assertEqual(out, BEFORE)
            self.assertEqual(retry["examined"], 32)
            self.assertEqual(retry["changedExtractorRetryPendingBefore"], 26)
            self.assertEqual(retry["changedExtractorPriorityChecks"], 8)
            self.assertEqual(retry["changedExtractorRetryPendingAfter"], 18)
            self.assertEqual(retry["openAgendaExamined"], 6)
            self.assertEqual(retry["officialGenreTaggedExamined"], 8)
            self.assertEqual(len(old_ids & {c["candidateId"]
                                           for c in retry["candidateChecks"]}), 8)
            self.assertEqual(retry["firstReviewInMemory"], 24)
            # A second cycle on the same revision consumes remaining stale
            # rows, but never gives the newly failed rows priority again.
            _, next_report = pipeline.build({}, CATALOGUE, BEFORE, TODAY,
                                            slot=0, limit=32, prior=retry)
            self.assertEqual(next_report["changedExtractorRetryPendingBefore"], 18)
            self.assertLess(next_report["changedExtractorRetryPendingAfter"], 18)
            self.assertLessEqual(next_report["changedExtractorPriorityChecks"], 8)
            self.assertFalse(next_report["publicationAllowed"])

    def test_frequent_extractor_revisions_rotate_priority_instead_of_first_rows(self):
        queue = [row("unknown", i) for i in range(48)]
        ordinary = queue[32:48]
        stale = queue[:32]
        keys = [pipeline._review_key(r) for r in stale]
        # Simulate a new revision between every review cycle. Even though
        # all failures become stale again, every old retry must get a turn.
        memory = list(reversed(keys))
        seen = set()
        for cycle in range(8):
            revision = f"{cycle+2:064x}"
            failures = {key: f"{cycle+1:064x}" for key in keys}
            window, picked, pending = pipeline._prioritize_extraction_retries(
                ordinary, queue, failures, revision, 16,
                recency={k: i for i, k in enumerate(memory)})
            self.assertEqual(pending, 32)
            self.assertEqual(len(picked), 4)
            self.assertEqual(len(window), 16)
            self.assertFalse(seen & picked)
            self.assertEqual(len({pipeline._review_key(r) for r in window}), 16)
            seen.update(picked)
            ordered = [pipeline._review_key(r) for r in window
                       if pipeline._review_key(r) in picked]
            memory = [k for k in memory if k not in picked] + ordered
        self.assertEqual(seen, set(keys))
        # A newly geocorrected candidate keeps precedence over the oldest
        # extraction failure, without increasing the total retry budget.
        recent = keys[0]
        _, picked, _ = pipeline._prioritize_extraction_retries(
            ordinary, queue, {k: "a"*64 for k in keys}, "b"*64, 16,
            geo_stale={recent}, recency={k: i for i, k in enumerate(memory)})
        self.assertIn(recent, picked)
        self.assertEqual(len(picked), 4)

    def test_legacy_extraction_retry_migration_and_untrusted_state(self):
        queue = [row("unknown", i) for i in range(60)]
        reason = next(iter(pipeline._EXTRACTION_REASONS))
        def fail(row, *args, **kwargs):
            raise ValueError(reason)
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=fail), \
             mock.patch.object(pipeline, "_extractor_revision", return_value="c" * 64):
            _, first = pipeline.build({}, CATALOGUE, BEFORE, TODAY, slot=0)
            legacy = {k: v for k, v in first.items()
                      if k not in ("extractionRetryMemory", "extractorRevision")}
            _, result = pipeline.build({}, CATALOGUE, BEFORE, TODAY, slot=0, prior=legacy)
            self.assertEqual(result["changedExtractorRetryPendingBefore"], 16)
            self.assertEqual(result["changedExtractorPriorityChecks"], 4)
            self.assertEqual(result["firstReviewInMemory"], 12)
            for invalid in (
                    {**legacy, "publicationAllowed": True},
                    {**first, "extractionRetryMemory": {"unknown": "a" * 64}},
                    {**first, "extractionRetryMemory": {k: [] for k in first["recentReviewKeys"]}},
                    {**first, "extractionRetryMemory": []}):
                _, report = pipeline.build({}, CATALOGUE, BEFORE, TODAY, slot=0, prior=invalid)
                self.assertEqual(report["changedExtractorPriorityChecks"], 0)
                self.assertEqual(report["examined"], 16)

    def test_missing_address_replay_migrates_existing_memory_once_per_revision(self):
        queue = [row("unknown", i) for i in range(60)]
        old, new = "a" * 64, "b" * 64
        reason = ("publisher_recheck: Unlisted official source: no unique exact "
                  "first-party MusicEvent: venue_address_missing")
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=ValueError(reason)), \
             mock.patch.object(pipeline, "_extractor_revision", return_value=old):
            _, first = pipeline.build({}, CATALOGUE, BEFORE, TODAY, limit=16)
            self.assertEqual(len(first["extractionRetryMemory"]), 16)
        # Simulate the preceding release: it knew the revision but did not
        # retain this reason in its existing extraction retry dictionary.
        prior = {**first, "extractionRetryMemory": {}}
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=ValueError(reason)), \
             mock.patch.object(pipeline, "_extractor_revision", return_value=new):
            out, retry = pipeline.build({}, CATALOGUE, BEFORE, TODAY,
                                        limit=16, prior=prior)
            self.assertEqual(out, BEFORE)
            self.assertEqual(retry["changedExtractorRetryPendingBefore"], 16)
            self.assertEqual(retry["changedExtractorPriorityChecks"], 4)
            self.assertEqual(retry["changedExtractorRetryPendingAfter"], 12)
            self.assertFalse(retry["publicationAllowed"])
            _, again = pipeline.build({}, CATALOGUE, BEFORE, TODAY,
                                      limit=16, prior=retry)
            self.assertEqual(again["changedExtractorRetryPendingBefore"], 12)
            self.assertLess(again["changedExtractorRetryPendingAfter"], 12)
            _, invalid = pipeline.build({}, CATALOGUE, BEFORE, TODAY,
                                        limit=16, prior={**prior, "publicationAllowed": True})
            self.assertEqual(invalid["changedExtractorPriorityChecks"], 0)

    def test_venue_identity_holds_migrate_and_retry_only_after_code_change(self):
        queue = [row("unknown", i) for i in range(60)]
        for reason in sorted(pipeline._VENUE_IDENTITY_REPLAY_REASONS):
            with self.subTest(reason=reason), \
                 mock.patch.object(pipeline, "eligible", return_value=queue), \
                 mock.patch.object(pipeline, "propose", side_effect=ValueError(reason)):
                with mock.patch.object(pipeline, "_extractor_revision", return_value="a"*64):
                    _, first = pipeline.build({}, CATALOGUE, BEFORE, TODAY, limit=16)
                    self.assertEqual(len(first["extractionRetryMemory"]), 16)
                    prior = {**first, "extractionRetryMemory": {}}
                    _, unchanged = pipeline.build({}, CATALOGUE, BEFORE, TODAY, limit=16, prior=prior)
                    self.assertEqual(unchanged["changedExtractorPriorityChecks"], 0)
                with mock.patch.object(pipeline, "_extractor_revision", return_value="b"*64):
                    out, retry = pipeline.build({}, CATALOGUE, BEFORE, TODAY, limit=16, prior=prior)
                    self.assertEqual(retry["changedExtractorRetryPendingBefore"], 16)
                    self.assertEqual(retry["changedExtractorPriorityChecks"], 4)
                    self.assertEqual(retry["changedExtractorRetryPendingAfter"], 12)
                    self.assertEqual(out, BEFORE)
                    self.assertFalse(retry["publicationAllowed"])
                    _, again = pipeline.build({}, CATALOGUE, BEFORE, TODAY, limit=16, prior=retry)
                    self.assertLess(again["changedExtractorRetryPendingAfter"], 12)
                    self.assertLessEqual(again["changedExtractorPriorityChecks"], 4)

    def test_visible_detail_holds_migrate_and_retry_only_after_reader_revision(self):
        queue = [row("unknown", i) for i in range(60)]
        expected = {
            prefix + reason
            for prefix in ("official_event_content: visible detail: ",
                           "official_event_content: Source admission: visible detail: ")
            for reason in ("unique_date_bill_genre_room_card_missing",
                           "city_or_exact_footer_address_missing",
                           "artist_heading_date_mismatch", "invalid_artist_heading",
                           "single_h1_missing")
        }
        self.assertEqual(pipeline._VISIBLE_DETAIL_REPLAY_REASONS, expected)
        for reason in sorted(expected):
            with self.subTest(reason=reason), \
                 mock.patch.object(pipeline, "eligible", return_value=queue), \
                 mock.patch.object(pipeline, "propose", side_effect=ValueError(reason)):
                with mock.patch.object(pipeline, "_extractor_revision", return_value="a"*64):
                    _, first = pipeline.build({}, CATALOGUE, BEFORE, TODAY, limit=16)
                    self.assertEqual(len(first["extractionRetryMemory"]), 16)
                    prior = {**first, "extractionRetryMemory": {}}
                    _, unchanged = pipeline.build({}, CATALOGUE, BEFORE, TODAY, limit=16, prior=prior)
                    self.assertEqual(unchanged["changedExtractorPriorityChecks"], 0)
                with mock.patch.object(pipeline, "_extractor_revision", return_value="b"*64):
                    out, retry = pipeline.build({}, CATALOGUE, BEFORE, TODAY, limit=16, prior=prior)
                    self.assertEqual(out, BEFORE)
                    self.assertFalse(retry["publicationAllowed"])
                    self.assertEqual(retry["changedExtractorRetryPendingBefore"], 16)
                    self.assertEqual(retry["changedExtractorPriorityChecks"], 4)
                    self.assertEqual(retry["changedExtractorRetryPendingAfter"], 12)
                    _, again = pipeline.build({}, CATALOGUE, BEFORE, TODAY, limit=16, prior=retry)
                    self.assertLess(again["changedExtractorRetryPendingAfter"], 12)
                    self.assertLessEqual(again["changedExtractorPriorityChecks"], 4)

    def test_extraction_revision_ignores_unrelated_failure_reasons(self):
        queue = [row("unknown", i) for i in range(40)]
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=ValueError("date conflict")), \
             mock.patch.object(pipeline, "_extractor_revision", return_value="d" * 64):
            _, report = pipeline.build({}, CATALOGUE, BEFORE, TODAY)
            self.assertEqual(report["extractionRetryMemory"], {})
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=ValueError("date conflict")), \
             mock.patch.object(pipeline, "_extractor_revision", return_value="e" * 64):
            _, next_report = pipeline.build({}, CATALOGUE, BEFORE, TODAY, prior=report)
            self.assertEqual(next_report["changedExtractorPriorityChecks"], 0)
            self.assertEqual(next_report["firstReviewInMemory"], 16)

    def test_postal_hold_requeued_only_after_exact_venue_correction(self):
        import copy

        queue = [row("unknown", i) for i in range(60)]
        cat = {**CATALOGUE, "venues": [
            {"id": "official-room-" + str(i), "name": "Room " + str(i),
             "city": "Tours", "postalCode": "À vérifier", "address": "À vérifier",
             "geoPrecision": "centre de commune"}
            for i in range(13)]}
        reason = next(iter(pipeline._GEO_REPLAY_REASONS))
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=ValueError(reason)), \
             mock.patch.object(pipeline, "_extractor_revision", return_value="a" * 64):
            _, first = pipeline.build({}, cat, BEFORE, TODAY, limit=16)
            self.assertEqual(len(first["venueGeoRetryMemory"]), 16)
            _, unchanged = pipeline.build({}, cat, BEFORE, TODAY, limit=16, prior=first)
            self.assertEqual(unchanged["changedVenueGeoPriorityChecks"], 0)
            target = first["candidateChecks"][0]["venueId"]
            corrected = copy.deepcopy(cat)
            next(v for v in corrected["venues"] if v["id"] == target).update(
                postalCode="37000", address="12 rue Exemple",
                geoSource="https://www.openstreetmap.org/way/123",
                geoPrecision="named-site-area", latitude=47.395, longitude=0.688)
            out, retry = pipeline.build({}, corrected, BEFORE, TODAY, limit=16, prior=first)
            self.assertGreater(retry["changedVenueGeoRetryPendingBefore"], 0)
            self.assertGreater(retry["changedVenueGeoPriorityChecks"], 0)
            self.assertLessEqual(retry["changedVenueGeoPriorityChecks"], 4)
            self.assertEqual(retry["changedVenueGeoRetryPendingAfter"], 0)
            self.assertEqual(out, BEFORE)
            self.assertFalse(retry["publicationAllowed"])
            self.assertEqual(retry["examined"], 16)
            _, again = pipeline.build({}, corrected, BEFORE, TODAY, limit=16, prior=retry)
            self.assertEqual(again["changedVenueGeoPriorityChecks"], 0)
            legacy = {k: v for k, v in first.items() if k != "venueGeoRetryMemory"}
            _, migrated = pipeline.build({}, corrected, BEFORE, TODAY, limit=16, prior=legacy)
            self.assertGreater(migrated["changedVenueGeoPriorityChecks"], 0)
            _, invalid = pipeline.build({}, corrected, BEFORE, TODAY, limit=16,
                                        prior={**first, "publicationAllowed": True})
            self.assertEqual(invalid["changedVenueGeoPriorityChecks"], 0)

    def test_publisher_postal_holds_requeued_on_changed_code_without_venue_change(self):
        queue = [row("unknown", i) for i in range(60)]
        cat = {**CATALOGUE, "venues": [
            {"id": "official-room-" + str(i), "name": "Room " + str(i),
             "city": "Tours", "postalCode": "À vérifier", "address": "À vérifier",
             "geoPrecision": "centre de commune"}
            for i in range(13)]}
        for reason in sorted(pipeline._GEO_REPLAY_REASONS):
            with self.subTest(reason=reason), \
                 mock.patch.object(pipeline, "eligible", return_value=queue), \
                 mock.patch.object(pipeline, "propose", side_effect=ValueError(reason)):
                with mock.patch.object(pipeline, "_extractor_revision", return_value="a"*64):
                    _, first = pipeline.build({}, cat, BEFORE, TODAY, limit=16)
                    self.assertEqual(len(first["extractionRetryMemory"]), 16)
                    self.assertEqual(len(first["venueGeoRetryMemory"]), 16)
                    # Simulate an older report which only knew the geo route.
                    prior = {**first, "extractionRetryMemory": {}}
                    _, same = pipeline.build({}, cat, BEFORE, TODAY, limit=16, prior=prior)
                    self.assertEqual(same["changedExtractorPriorityChecks"], 0)
                with mock.patch.object(pipeline, "_extractor_revision", return_value="b"*64):
                    out, changed = pipeline.build({}, cat, BEFORE, TODAY, limit=16, prior=prior)
                    self.assertEqual(changed["changedExtractorRetryPendingBefore"], 16)
                    self.assertEqual(changed["changedExtractorPriorityChecks"], 4)
                    self.assertEqual(changed["changedVenueGeoPriorityChecks"], 0)
                    self.assertEqual(changed["changedExtractorRetryPendingAfter"], 12)
                    self.assertEqual(out, BEFORE)
                    self.assertFalse(changed["publicationAllowed"])
                    _, again = pipeline.build({}, cat, BEFORE, TODAY, limit=16, prior=changed)
                    self.assertLess(again["changedExtractorRetryPendingAfter"], 12)
                    self.assertLessEqual(again["changedExtractorPriorityChecks"], 4)

    def test_retry_rotation_diversifies_large_failed_agenda(self):
        crowded = [(r[0], r[1], "crowded-venue", r[3])
                   for r in [row("unknown", i) for i in range(32)]]
        others = [(r[0], r[1], f"small-venue-{i}", r[3])
                  for i, r in enumerate([row("unknown", i) for i in range(32, 40)])]
        ordinary = [row("unknown", i) for i in range(40, 88)]
        stale = crowded + others
        queue = stale + ordinary
        memory = {pipeline._review_key(r): i for i, r in enumerate(stale)}
        old, new = "a" * 64, "b" * 64
        failures = {key: old for key in memory}
        window, chosen, pending = pipeline._prioritize_extraction_retries(
            ordinary, queue, failures, new, 48, recency=memory)
        selected = [r for r in window if pipeline._review_key(r) in chosen]
        self.assertEqual(len(window), 48)
        self.assertEqual(len(chosen), 12)
        self.assertEqual(pending, 40)
        self.assertEqual(len({r[2] for r in selected}), 9)
        self.assertEqual(sum(r[2] == "crowded-venue" for r in selected), 4)
        # Every geographic retry still precedes extraction-only retries.
        geo = {pipeline._review_key(r) for r in crowded[:6]}
        window, chosen, _ = pipeline._prioritize_extraction_retries(
            ordinary, queue, failures, new, 48, geo_stale=geo, recency=memory)
        self.assertTrue(geo <= chosen)
        self.assertEqual(len(chosen), 12)

    def test_geographic_and_extractor_retries_share_one_budget(self):
        queue = [row("unknown", i) for i in range(50)]
        window = queue[20:36]
        old = "a" * 64
        new = "b" * 64
        extraction = {pipeline._review_key(r): old for r in queue[:10]}
        geographic = {pipeline._review_key(r) for r in queue[10:20]}
        actual, prioritized, pending = pipeline._prioritize_extraction_retries(
            window, queue, extraction, new, 16, geo_stale=geographic)
        self.assertEqual(len(actual), 16)
        self.assertEqual(len(prioritized), 4)
        self.assertTrue(prioritized <= geographic)
        self.assertEqual(pending, 10)

    def test_double_budget_reuses_unused_lanes(self):
        queue = [row("unknown", i) for i in range(40)]
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=ValueError("Held")):
            _, report = pipeline.build({}, CATALOGUE, BEFORE, TODAY,
                                       slot=0, limit=32)
            self.assertEqual(report["examined"], 32)
            self.assertEqual(report["otherOfficialExamined"], 32)
            self.assertEqual(report["officialGenreTaggedExamined"], 0)

    def test_legacy_report_can_advance_same_slot_and_untrusted_memory_ignored(self):
        queue = [row("unknown", i) for i in range(40)]
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=ValueError("Held")):
            _, first = pipeline.build({}, CATALOGUE, BEFORE, TODAY, slot=1)
            legacy = {k: v for k, v in first.items() if k != "recentReviewKeys"}
            _, second = pipeline.build({}, CATALOGUE, BEFORE, TODAY,
                                        slot=1, prior=legacy)
            first_ids = {c["candidateId"] for c in first["candidateChecks"]}
            second_ids = {c["candidateId"] for c in second["candidateChecks"]}
            self.assertFalse(first_ids & second_ids)
            _, invalid = pipeline.build({}, CATALOGUE, BEFORE, TODAY, slot=1,
                                         prior={**first, "publicationAllowed": True})
            self.assertEqual(first["candidateChecks"], invalid["candidateChecks"])

    def test_all_unknown_sources_unchanged_rotation(self):
        queue = [row("unknown", i) for i in range(50)]
        seen = set()
        for tick in range(5):
            report = self.run_day(queue,
                                  TODAY + dt.timedelta(days=tick // 3),
                                  tick % 3)
            self.assertEqual(report["officialGenreTaggedExamined"], 0)
            seen.update(x["candidateId"] for x in report["candidateChecks"])
        self.assertEqual(len(seen), 50)


if __name__ == "__main__":
    unittest.main()


class FocusedExtractionRetryTests(unittest.TestCase):
    def test_focus_reserves_only_half_and_keeps_geography_first(self):
        queue = [row("unknown", i) for i in range(64)]
        keys = [pipeline._review_key(r) for r in queue]
        failures = {k: "a"*64 for k in keys[:32]}
        recent_focus = set(keys[20:32])
        window, chosen, pending = pipeline._prioritize_extraction_retries(
            queue[32:64], queue, failures, "b"*64, 32,
            recency={k: i for i, k in enumerate(keys)}, focus=recent_focus)
        self.assertEqual(pending, 32)
        self.assertEqual(len(window), 32)
        self.assertEqual(len(chosen), 8)
        self.assertEqual(len(chosen & recent_focus), 4)
        self.assertEqual(len(chosen - recent_focus), 4)
        geo = set(keys[10:18])
        _, selected, _ = pipeline._prioritize_extraction_retries(
            queue[32:64], queue, failures, "b"*64, 32,
            recency={k: i for i, k in enumerate(keys)}, focus=recent_focus,
            geo_stale=geo)
        self.assertEqual(selected, geo)

    def test_reason_memory_is_exact_bounded_and_revision_gated(self):
        queue = [row("unknown", i) for i in range(64)]
        keys = [pipeline._review_key(r) for r in queue]
        reason = pipeline._MISSING_ADDRESS_REPLAY
        failures = {k: "a"*64 for k in keys[:16]}
        old = {"schema": pipeline.SCHEMA, "publicationAllowed": False,
               "privateApprovalApplied": False,
               "extractionRetryMemory": failures,
               "extractionRetryReasonMemory": {keys[0]: reason, keys[1]: "invented",
                                                keys[30]: reason},
               "candidateChecks": [{"candidateId": queue[2][3]["candidateId"],
                                     "date": queue[2][1], "venueId": queue[2][2],
                                     "state": "held_event_or_source_not_verified",
                                     "reason": reason}]}
        result = pipeline._retry_reason_memory(old, queue, failures)
        self.assertEqual(result, {keys[0]: reason, keys[2]: reason})
        self.assertEqual(pipeline._retry_reason_memory(
            dict(old, publicationAllowed=True), queue, failures), {})
        _, chosen, pending = pipeline._prioritize_extraction_retries(
            queue[16:32], queue, failures, "a"*64, 16, focus=set(result))
        self.assertEqual(chosen, set())
        self.assertEqual(pending, 0)


class RetryOutcomeMetricsTests(unittest.TestCase):
    def test_outcomes_count_only_examined_and_do_not_claim_publication(self):
        queue = [row("unknown", i) for i in range(4)]
        reason = pipeline._MISSING_ADDRESS_REPLAY
        keys = [pipeline._review_key(r) for r in queue]
        prior = {"schema": pipeline.SCHEMA, "publicationAllowed": False,
                 "privateApprovalApplied": False,
                 "extractionRetryMemory": {k: "a"*64 for k in keys[:3]},
                 "extractionRetryReasonMemory": {k: reason for k in keys[:3]}}
        def outcome(candidate, *args, **kwargs):
            if candidate == queue[0]:
                return {"event": {"id": "test-event"}, "newArtists": []}
            raise ValueError(reason if candidate == queue[1] else "different hold")
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=outcome), \
             mock.patch.object(pipeline, "_extractor_revision", return_value="b"*64):
            output, report = pipeline.build({}, CATALOGUE, BEFORE, TODAY,
                                            limit=4, prior=prior)
        cohorts = report["retryOutcomeByCohort"]
        self.assertEqual(cohorts["focused_extractor"],
                         {"examined": 3, "proposed": 1, "held": 2})
        self.assertEqual(cohorts["ordinary"],
                         {"examined": 1, "proposed": 0, "held": 1})
        self.assertEqual(sum(c["examined"] for c in cohorts.values()), report["examined"])
        self.assertEqual(report["retryOutcomeByPreviousReason"][reason],
                         {"examined": 3, "proposed": 1, "held_same_reason": 1,
                          "held_different_reason": 1, "held_unknown_previous": 0})
        self.assertEqual(len(output["approvals"]), 1)
        self.assertFalse(report["privateApprovalApplied"])
        self.assertFalse(report["publicationAllowed"])

    def test_legacy_and_unchanged_revision_not_misclassified(self):
        queue = [row("unknown", i) for i in range(2)]
        keys = [pipeline._review_key(r) for r in queue]
        prior = {"schema": pipeline.SCHEMA, "publicationAllowed": False,
                 "privateApprovalApplied": False,
                 "extractionRetryMemory": {keys[0]: "legacy", keys[1]: "b"*64}}
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=ValueError("Held")), \
             mock.patch.object(pipeline, "_extractor_revision", return_value="b"*64):
            _, report = pipeline.build({}, CATALOGUE, BEFORE, TODAY,
                                       limit=2, prior=prior)
        self.assertEqual(report["retryOutcomeByCohort"]["other_extractor"]["examined"], 1)
        self.assertEqual(report["retryOutcomeByCohort"]["ordinary"]["examined"], 1)
        self.assertEqual(report["retryOutcomeByPreviousReason"]["unknown_previous_reason"],
                         {"examined": 1, "proposed": 0, "held_same_reason": 0,
                          "held_different_reason": 0, "held_unknown_previous": 1})


class CurrentReaderFocusTests(unittest.TestCase):
    def test_split_card_holds_migrate_into_existing_focus_without_new_quota(self):
        queue = [row("unknown", i) for i in range(64)]
        keys = [pipeline._review_key(r) for r in queue]
        for reason in ("single_h1_missing", "city_or_exact_footer_address_missing"):
            for prefix in ("official_event_content: visible detail: ",
                           "official_event_content: Source admission: visible detail: "):
                code = prefix + reason
                with self.subTest(code=code):
                    prior = {"schema": pipeline.SCHEMA, "publicationAllowed": False,
                             "privateApprovalApplied": False,
                             "extractorRevision": "a"*64,
                             "extractionRetryMemory": {},
                             "candidateChecks": [
                                 {"candidateId": r[3]["candidateId"], "date": r[1],
                                  "venueId": r[2], "state": "held_event_or_source_not_verified",
                                  "reason": code} for r in queue[:16]]}
                    memory = pipeline._retry_memory(prior, queue)
                    reasons = pipeline._retry_reason_memory(prior, queue, memory)
                    self.assertEqual(memory, {k: "a"*64 for k in keys[:16]})
                    self.assertEqual(reasons, {k: code for k in keys[:16]})
                    self.assertIn(code, pipeline._RETRY_FOCUS_REASONS)
                    unchanged, picked, pending = pipeline._prioritize_extraction_retries(
                        queue[16:32], queue, memory, "a"*64, 16, focus=set(reasons))
                    self.assertEqual(unchanged, queue[16:32])
                    self.assertEqual(picked, set())
                    self.assertEqual(pending, 0)
                    updated, picked, pending = pipeline._prioritize_extraction_retries(
                        queue[16:32], queue, memory, "b"*64, 16, focus=set(reasons))
                    self.assertEqual(len(updated), 16)
                    self.assertEqual(len(picked), 4)
                    self.assertEqual(pending, 16)

    def test_current_repair_families_use_existing_revision_gated_focus(self):
        queue = [row("unknown", i) for i in range(8)]
        keys = [pipeline._review_key(r) for r in queue]
        bill = ("official_event_content: Source admission: unique first-party "
                "music event not found: named_bill_missing_or_ambiguous")
        card = ("official_event_content: Source admission: visible detail: "
                "unique_date_bill_genre_room_card_missing")
        location = pipeline._MISSING_ADDRESS_REPLAY
        unrelated = ("official_event_content: Source admission: visible detail: "
                     "artist_heading_date_mismatch")
        prior = {"schema": pipeline.SCHEMA, "publicationAllowed": False,
                 "privateApprovalApplied": False,
                 "extractionRetryMemory": {
                     **{k: "a"*64 for k in keys[:4]}, keys[4]: "b"*64},
                 "extractionRetryReasonMemory": dict(zip(
                     keys[:5], [bill, card, location, unrelated, bill]))}
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=ValueError("Held")), \
             mock.patch.object(pipeline, "_extractor_revision", return_value="b"*64):
            output, report = pipeline.build({}, CATALOGUE, BEFORE, TODAY,
                                            limit=8, prior=prior)
        self.assertEqual(report["focusedExtractorRetryPendingBefore"], 3)
        self.assertEqual(report["focusedExtractorRetryExamined"], 3)
        self.assertEqual(report["retryOutcomeByCohort"]["other_extractor"]["examined"], 1)
        self.assertEqual(report["retryOutcomeByCohort"]["ordinary"]["examined"], 4)
        self.assertEqual(report["examined"], 8)
        self.assertEqual(output, BEFORE)
        self.assertFalse(report["publicationAllowed"])
