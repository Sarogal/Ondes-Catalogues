"""Real storage contracts and scoped visual view; no live network."""
import copy
import datetime as dt
import unittest

import music_visual_library_view as view
import music_visual_reference_inventory as inventory
import artist_genre_preflight as preflight
from scripts import musicbrainz_batch_pilot_storage as storage
from scripts import music_international_admission_scheduler as scheduler

DAY = dt.date(2026, 12, 15)
Q = "Q12345"
M = "12345678-1234-4234-8234-123456789abc"
URL = "https://band.example.org/"


def fixtures():
    e = {"schema": "grossesondes.concert.artist-encyclopedia.v1",
         "asOf": DAY.isoformat(), "publicationAllowed": False, "approvalsProposed": 0,
         "artists": {"band": {"artistId": "band", "publicationAllowed": False,
             "status": "catalogue_identity", "officialSourceUrls": [URL],
             "editorialEligibility": {"status": "accepted", "scope": "artist_music_only",
                 "eventPublicationAllowed": False, "basis": ["verified_individual_genre"]}}}}
    proof = {"evidenceKind": "reciprocal_international_directory_genre",
             "wikidataId": Q, "musicbrainzId": M, "name": "Group", "artistType": "Group",
             "genreQids": ["Q38848"], "genres": ["heavy metal"],
             "genreEvidenceLicenses": {"wikidata:P136": "CC0-1.0"},
             "genreEvidenceBySource": {"wikidata:P136": ["Q38848"]},
             "genreConfidence": "wikidata_only", "commercialReuseCleared": False,
             "scope": "artist_music_only", "requiresEditorialAdmission": True,
             "eventPublicationAllowed": False}
    a = scheduler.empty()
    a["admissions"]["artists"][Q] = {k:v for k,v in proof.items()
                                      if k != "requiresEditorialAdmission"}
    a["admissions"]["artists"][Q].update(status="accepted", admittedAt=DAY.isoformat())
    b = storage.empty()
    b["pilot"].update(day=DAY.isoformat(), dailyRequests=1,
                      attempts={Q+":"+M: {"status": "qualified", "retryAt": 0}})
    b["reports"][DAY.isoformat()] = {"schema": storage.REPORT_SCHEMA, "sourceSha256": "a"*64,
        "archiveDate": DAY.isoformat(), "observedOn": DAY.isoformat(),
        "candidatePairs": 1, "rowsScanned": 1, "identityMatches": 1,
        "qualifiedProofCount": 1, "unconfirmedCount": 0, "privateProofs": [proof],
        "requiresEditorialAdmission": True, "eventPublicationAllowed": False,
        "commercialReuseCleared": False,
        "logoFileHints": [{"wikidataId": Q, "musicbrainzId": M,
                           "commonsFilenames": ["Group logo.svg"]}]}
    row = {"artistSource": "concert", "artistReference": "band",
           "sourceKind": "artist_official", "sourcePage": URL,
           "imageUrl": URL+"logo.svg", "observedAt": DAY.isoformat(), "variant": "unknown",
           "sha256": None, "rightsStatus": "unknown", "rightsEvidenceUrl": None}
    o = {"schema": preflight.SCHEMA, "asOf": DAY.isoformat(),
         "publicationAllowed": False, "approvalsProposed": 0,
         "visualReferences": {**inventory.empty(), "references": [row]}}
    return e, o, b, a


class VisualLibraryTests(unittest.TestCase):
    def test_combine_current_qualified_references_and_no_authority(self):
        args = fixtures()
        before = copy.deepcopy(args)
        result = view.build(*args, today=DAY)
        self.assertEqual(result["counts"]["observations"], 2)
        self.assertEqual(result["counts"]["eligibleArtistReferences"], 2)
        self.assertEqual(result["counts"]["distinctImageHashes"], 0)
        self.assertEqual(result["counts"]["rightsUnknown"], 2)
        self.assertFalse(result["recognitionAllowed"])
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertEqual(args, before)

    def test_qualification_without_admission_is_not_active(self):
        e, o, b, a = fixtures()
        a["admissions"]["artists"] = {}
        self.assertEqual(view.build(e,o,b,a,today=DAY)["counts"]["internationalObservations"], 0)

    def test_revocation_and_removed_official_source(self):
        e,o,b,a = fixtures()
        a["admissions"]["artists"] = {}
        a["admissions"]["revokedWikidataIds"] = [Q]
        a["admissions"]["revokedMusicBrainzIds"] = [M]
        e["artists"]["band"]["officialSourceUrls"] = []
        self.assertEqual(view.build(e,o,b,a,today=DAY)["inventory"]["references"], [])

    def test_same_qid_with_different_mbid_does_not_reuse_logo_hint(self):
        e,o,b,a = fixtures()
        a["admissions"]["artists"][Q]["musicbrainzId"] = "11111111-1111-4111-8111-111111111111"
        self.assertEqual(view.build(e,o,b,a,today=DAY)["counts"]["internationalObservations"], 0)

    def test_legacy_and_missing_sources_do_not_invent_logo(self):
        e,o,b,a = fixtures()
        del b["reports"][DAY.isoformat()]["logoFileHints"]
        del o["visualReferences"]
        self.assertEqual(view.build(e,o,b,a,today=DAY)["counts"]["observations"], 0)
        self.assertFalse(view.build(e,None,None,a,today=DAY)["batchMemoryAvailable"])

    def test_backfill_only_current_admitted_identity(self):
        e,o,b,a = fixtures()
        del b["reports"][DAY.isoformat()]["logoFileHints"]
        names = {"schema": "grossesondes.concert.wikidata-research.v1",
                 "publicationAllowed": False, "approvalsProposed": 0,
                 "logoBackfill": {"lastAttempt": DAY.isoformat(), "groups": {
                     Q: {"musicbrainzId": M, "observedOn": DAY.isoformat(),
                         "status": "found", "commonsFilenames": ["Group logo.svg"]}}}}
        self.assertEqual(view.build(e,o,b,a,today=DAY,names=names)["counts"]["internationalObservations"],1)
        a["admissions"]["artists"] = {}
        self.assertEqual(view.build(e,o,b,a,today=DAY,names=names)["counts"]["internationalObservations"],0)

    def test_invalid_source_report_rejected(self):
        e,o,b,a = fixtures()
        b["reports"][DAY.isoformat()]["logoFileHints"][0]["commonsFilenames"] = ["../bad.svg"]
        with self.assertRaises(ValueError):
            view.build(e,o,b,a,today=DAY)


if __name__ == "__main__":
    unittest.main()
