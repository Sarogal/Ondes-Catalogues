"""Same-lot raw admission and append-only parent validation."""
import copy
import unittest

from scripts import music_bulk_admission as bulk
from scripts import musicbrainz_batch_qualification as batch
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre
from test_musicbrainz_batch_qualification import BatchQualificationTests, DAY, Q, M, Q2, M2
from test_musicbrainz_batch_selection import NOW


class BulkAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.f = BatchQualificationTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.prior = bulk.scheduler.empty()
        self.private = bulk.single.empty()
        self.sha = self.f.fixture.archive(self.f.rows)
        self.ticket = {"keys":sorted(bulk.scheduler.pair_key(p["wikidataId"],p["musicbrainzId"])
                                      for p in self.f.pairs),
                       "reservedAt":NOW,"sourceSha256":self.sha}

    def qualify(self, *, rows=None, private=None):
        private = self.private if private is None else private
        if rows is not None:
            self.sha = self.f.fixture.archive(rows)
            self.ticket["sourceSha256"] = self.sha
        builder = bulk.BulkAdmission(self.prior,private,self.ticket,now=NOW,genre_attested=genre)
        report = batch.qualify(self.f.pairs,self.f.entities,
                      archive=self.f.fixture.path,expected_sha=self.sha,
                      archive_date=DAY,today=DAY,genre_attested=genre,
                      on_qualified=builder.observe)
        return report,builder.result()

    def test_raw_batch_admits_cc0_only_and_preserves_every_other_field(self):
        report,state = self.qualify()
        self.assertEqual(report["qualifiedProofCount"],2)
        self.assertEqual(set(state["admissions"]["artists"]),{Q2})
        self.assertEqual(bulk.validate_transition(self.prior,state,self.private,
                          self.ticket,report,today=DAY),1)
        self.assertEqual(self.prior,bulk.scheduler.empty())
        self.assertFalse(state["eventPublicationAllowed"])

    def test_duplicate_archive_rows_cannot_admit_before_scan_completes(self):
        report,state = self.qualify(rows=self.f.rows+[self.f.rows[1]])
        self.assertEqual(report["qualifiedProofCount"],1)
        self.assertEqual(state,self.prior)
        self.assertEqual(bulk.validate_transition(self.prior,state,self.private,
                          self.ticket,report,today=DAY),0)

    def test_revocation_in_private_registry_blocks_bulk_admission(self):
        private = bulk.single.empty()
        private["revoked"] = ["musicbrainz:"+M2]
        report,state = self.qualify(private=private)
        self.assertEqual(state,self.prior)
        self.assertEqual(bulk.validate_transition(self.prior,state,private,
                         self.ticket,report,today=DAY),0)

    def test_tampered_result_and_old_report_rejected(self):
        report,state = self.qualify()
        for bad in (dict(state,dailyAttempts=1), self.prior):
            with self.assertRaises(ValueError):
                bulk.validate_transition(self.prior,bad,self.private,self.ticket,report,today=DAY)
        with self.assertRaises(ValueError):
            bulk.validate_transition(self.prior,state,self.private,self.ticket,None,today=DAY)
        with self.assertRaises(ValueError):
            bulk.validate_transition(self.prior,state,self.private,self.ticket,
                                    dict(report,sourceSha256="0"*64),today=DAY)

    def test_hold_cannot_create_admissions(self):
        self.assertEqual(bulk.validate_transition(self.prior,self.prior,self.private,
                          self.ticket,None,today=DAY),0)
