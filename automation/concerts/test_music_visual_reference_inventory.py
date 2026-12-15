"""Synthetic tests; no images or network required."""
import copy
import datetime as dt
import unittest

import music_visual_reference_inventory as visual


def row(**changes):
    return {"artistSource": "concert", "artistReference": "band-a",
            "sourceKind": "artist_official",
            "sourcePage": "https://band.example/press",
            "imageUrl": "https://band.example/logo.png",
            "observedAt": "2026-12-15", "variant": "wordmark",
            "sha256": "a" * 64, "rightsStatus": "unknown",
            "rightsEvidenceUrl": None, **changes}


DAY = dt.date(2026, 12, 15)


def sources():
    def local(ident, status="accepted"):
        return {"artistId": ident, "publicationAllowed": False,
                "status": "catalogue_identity",
                "editorialEligibility": {"status": status, "scope": "artist_music_only",
                    "eventPublicationAllowed": False,
                    "basis": ["verified_individual_genre"] if status == "accepted" else []}}
    encyclopedia = {"schema": "grossesondes.concert.artist-encyclopedia.v1",
                    "publicationAllowed": False, "approvalsProposed": 0,
                    "asOf": DAY.isoformat(),
                    "artists": {"band-a": local("band-a"), "band-b": local("band-b"),
                                "outside": local("outside", "pending")}}
    international = {"schema": "grossesondes.music.international-admissions.v1",
                     "eventPublicationAllowed": False, "artists": {},
                     "revokedWikidataIds": [], "revokedMusicBrainzIds": []}
    return {"encyclopedia": encyclopedia, "international": international, "today": DAY}


def add(state, rows):
    return visual.add(state, rows, **sources())


class VisualReferenceInventoryTests(unittest.TestCase):
    def test_append_and_preserve_distinct_variants_without_mutating(self):
        state = add(visual.empty(), [row()])
        saved = copy.deepcopy(state)
        result = add(state, [row(), row(variant="symbol", sha256="b" * 64)])
        self.assertEqual(len(result["references"]), 2)
        self.assertEqual(state, saved)
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["eventPublicationAllowed"])

    def test_same_image_different_artist_is_detected_not_merged(self):
        result = add(visual.empty(), [row(), row(artistReference="band-b")])
        counts = visual.coverage(result)
        self.assertEqual(counts["artistReferencesWithObservations"], 2)
        self.assertEqual(counts["hashesWithMultipleArtistReferences"], 1)
        self.assertEqual(counts["distinctImageHashes"], 1)

    def test_url_only_observation_is_not_a_downloaded_image(self):
        state = add(visual.empty(), [row(sha256=None)])
        self.assertEqual(visual.coverage(state)["distinctImageHashes"], 0)

    def test_reject_invalid_metadata_and_unreviewed_publication_flags(self):
        for changes in ({"sourcePage": "http://band.example/press"},
                        {"imageUrl": "https://user:pass@band.example/logo"},
                        {"sha256": "bad"}, {"observedAt": "2026-02-30"},
                        {"artistSource": "festival_name"},
                        {"artistSource": "international", "artistReference": "band"},
                        {"publicationAllowed": True},
                        {"rightsStatus": "permission_documented"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                add(visual.empty(), [row(**changes)])

    def test_rights_metadata_does_not_authorize_publication(self):
        state = add(visual.empty(), [row(
            rightsStatus="license_documented",
            rightsEvidenceUrl="https://band.example/license")])
        self.assertFalse(state["publicationAllowed"])
        self.assertFalse(visual.coverage(state)["eventPublicationAllowed"])


    def test_scope_is_required_before_collection_or_storage(self):
        scope = sources()
        self.assertEqual(visual.eligible_artist_refs(**scope),
                         frozenset({("concert", "band-a"), ("concert", "band-b")}))
        with self.assertRaises(ValueError):
            visual.add(visual.empty(), [row(artistReference="outside")], **scope)
        with self.assertRaises(ValueError):
            visual.add(visual.empty(), [row(artistReference="unlisted")], **scope)

    def test_retired_artist_removed_from_active_index_not_history(self):
        state = add(visual.empty(), [row()])
        scope = sources()
        scope["encyclopedia"]["artists"]["band-a"]["status"] = "retired"
        self.assertEqual(visual.active_references(state, **scope), [])
        self.assertEqual(len(state["references"]), 1)

    def test_international_group_only_and_future_admissions_excluded(self):
        scope = sources()
        registry = scope["international"]
        for q, kind, day, mbid in (
                ("Q1", "Group", "2026-12-14", "11111111-1111-4111-8111-111111111111"),
                ("Q2", "Person", "2026-12-14", "22222222-2222-4222-8222-222222222222"),
                ("Q3", "Group", "2026-12-16", "33333333-3333-4333-8333-333333333333")):
            registry["artists"][q] = {"wikidataId": q, "musicbrainzId": mbid,
                "name": "Artist " + q, "artistType": kind,
                "evidenceKind": "reciprocal_international_directory_genre",
                "genreQids": ["Q132438"], "genres": ["black metal"],
                "scope": "artist_music_only", "status": "accepted",
                "eventPublicationAllowed": False, "admittedAt": day}
        self.assertIn(("international", "Q1"), visual.eligible_artist_refs(**scope))
        self.assertNotIn(("international", "Q2"), visual.eligible_artist_refs(**scope))
        self.assertNotIn(("international", "Q3"), visual.eligible_artist_refs(**scope))


if __name__ == "__main__":
    unittest.main()
