"""Rehearse the encyclopedia fallback against exact official event evidence."""
import copy
import unittest
from unittest.mock import patch
from scripts import music_concerts_blocked_preview as preview
from automation.concerts import dynamic_osm_official_proposals as proposals
from test_music_publisher_integrated_preview import PublisherIntegratedMusicPreviewTests
from test_music_publisher_directory_scope import WD_URL
from test_concerts_dynamic_existing_venue import BASE, EVENT, VENUE_ID, TODAY


class BlockedPreviewTests(unittest.TestCase):
    def setUp(self):
        self.fixture = PublisherIntegratedMusicPreviewTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.git = self.fixture.git
        # The inherited replay fixture admits New Band on December 3,
        # whereas its historical event test runs on November 21. Make
        # this end-to-end fixture chronological without weakening preview.
        state = copy.deepcopy(self.fixture.context._single)
        for row in state["artists"].values():
            row["admittedAt"] = TODAY.isoformat()
        self.git.priv.put(preview.storage.memories.SINGLE_TARGET, state)
        venue = next(v for v in BASE["venues"] if v["id"] == VENUE_ID)
        self.candidate = {
            "sourceUrl": EVENT, "sourcePage": EVENT, "eventDetailUrl": EVENT,
            "date": "2027-03-05", "leadArtist": "New Band",
            "venue": venue["name"], "city": venue["city"],
            "reviewBucket": "genre_unknown", "publicationAllowed": False,
            "reviewRequired": True, "possibleExistingConcert": False,
            "cancellationNotice": False}
        self.row = (EVENT, self.candidate["date"], VENUE_ID, self.candidate)
        self.git.priv.put("automation/concerts/approved.json",
                          {"schema":"grossesondes.concert.approvals.v1","approvals":[]})
        self.git.priv.put(preview.match.INTAKE_REGISTRY,
                          {"schema":"grossesondes.concert.intake.v1","items":{}})
        self.git.private_base = self.git.priv.commit()
        self.context = self.git.load()
        self.body = self.fixture.f.body

    # The producer uses the package import while the independent validator
    # uses the historical top-level import. Simulate both source readers;
    # the real validator itself is never mocked.
    def audit(self, rows, body=None, limit=8):
        with patch.object(proposals,"eligible",return_value=rows), \
             patch.object(proposals,"_site",return_value=next(
                 v for v in BASE["venues"] if v["id"]==VENUE_ID)), \
             patch.object(proposals,"_detail",return_value=EVENT), \
             patch.object(proposals.official_source,"official_origin",
                          return_value="https://nouveau-domaine-independant.fr/"), \
             patch.object(proposals.verified.official_source,"official_origin",
                          return_value="https://nouveau-domaine-independant.fr/"):
            return preview.preview(self.context,TODAY,limit=limit,
                                   fetch=lambda *_:self.body if body is None else body)

    def test_one_real_proposal_validated_but_not_exported(self):
        # Exercise the actual proposal first so CI exposes the precise rejection
        # rather than only the aggregate count. Keep the aggregate assertions.
        with patch.object(proposals,"_site",return_value=next(
                 v for v in BASE["venues"] if v["id"]==VENUE_ID)), \
             patch.object(proposals,"_detail",return_value=EVENT), \
             patch.object(proposals.official_source,"official_origin",
                          return_value="https://nouveau-domaine-independant.fr/"), \
             patch.object(proposals.verified.official_source,"official_origin",
                          return_value="https://nouveau-domaine-independant.fr/"):
            approval = proposals.propose(self.row,self.context._catalogue,TODAY,
                         fetch=lambda *_:self.body,music_snapshot=self.context)
            self.assertEqual(approval["officialEvidence"][0]["encyclopediaGenreSource"],
                             proposals.verified.ENCYCLOPEDIA_GENRE_SOURCE)
        result = self.audit([self.row])
        self.assertEqual(result["checkedCandidates"],1)
        self.assertEqual(result["encyclopediaProofsVerified"],1)
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertFalse(result["persistencePerformed"])
        self.assertEqual(self.git.priv.git("status","--porcelain"),"")
        self.assertEqual(self.git.pub.git("status","--porcelain"),"")

    def test_duplicate_rows_and_missing_name_do_not_spend_budget(self):
        other = copy.deepcopy(self.candidate)
        other["leadArtist"] = "Unrelated"
        result = self.audit([(EVENT,"2027-03-05",VENUE_ID,other),self.row,self.row])
        self.assertEqual(result["eligibleCandidates"],1)
        self.assertEqual(result["checkedCandidates"],1)

    def test_changed_event_or_missing_identity_is_held(self):
        for body in (self.body.replace("2027-03-05","2027-03-06"),
                     self.body.replace(WD_URL,"https://www.wikidata.org/wiki/Q8"),
                     self.body.replace('"eventStatus": ""','"eventStatus": "EventCancelled"')):
            result = self.audit([self.row],body=body)
            self.assertEqual(result["encyclopediaProofsVerified"],0)
            self.assertEqual(result["heldCandidates"],1)

    def test_future_admission_never_schedules_a_check(self):
        state = copy.deepcopy(self.context._single)
        import datetime as dt
        for row in state["artists"].values():
            row["admittedAt"] = (TODAY+dt.timedelta(days=1)).isoformat()
        self.git.priv.put(preview.storage.memories.SINGLE_TARGET,state)
        self.git.private_base = self.git.priv.commit()
        self.context = self.git.load()
        with patch.object(proposals,"eligible",side_effect=AssertionError("no eligible scan")):
            result = preview.preview(self.context,TODAY,
                                     fetch=lambda *_:self.fail("unexpected fetch"))
        self.assertEqual(result["admittedWikidataNames"],0)
        self.assertEqual(result["checkedCandidates"],0)
        self.assertFalse(result["eventPublicationAllowed"])

    def test_common_index_replays_real_proof_and_preserves_private_state(self):
        registry = {"schema":"grossesondes.concert.intake.v1","items":{
            "first":{"status":"pending_review","stableObservations":2,
                     "candidate":self.candidate},
            "other":{"status":"pending_review","stableObservations":2,
                     "candidate":{**self.candidate,"leadArtist":"Unknown Band"}}}}
        self.git.priv.put(preview.match.INTAKE_REGISTRY,registry)
        self.git.private_base = self.git.priv.commit()
        self.context = self.git.load()
        # Eligible returns the original candidate object from the selected
        # registry; mock selection only, not the independent event validator.
        def eligible(subset, catalogue, today):
            self.assertEqual(list(subset["items"]),["first"])
            return [(EVENT,self.candidate["date"],VENUE_ID,
                     subset["items"]["first"]["candidate"])]
        with patch.object(proposals,"eligible",side_effect=eligible), \
             patch.object(proposals,"_site",return_value=next(
                 v for v in BASE["venues"] if v["id"]==VENUE_ID)), \
             patch.object(proposals,"_detail",return_value=EVENT), \
             patch.object(proposals.official_source,"official_origin",
                          return_value="https://nouveau-domaine-independant.fr/"), \
             patch.object(proposals.verified.official_source,"official_origin",
                          return_value="https://nouveau-domaine-independant.fr/"):
            result = preview.preview_common(self.context,TODAY,fetch=lambda *_:self.body)
        self.assertEqual(result["coverage"]["reviewQueueRecords"],1)
        self.assertEqual(result["checkedCandidates"],1)
        self.assertEqual(result["encyclopediaProofsVerified"],1)
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertFalse(result["persistencePerformed"])
        self.assertEqual(self.git.priv.git("status","--porcelain"),"")
        self.assertEqual(self.git.pub.git("status","--porcelain"),"")
