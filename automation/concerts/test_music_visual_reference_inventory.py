"""Synthetic tests; no images or network required."""
import copy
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


class VisualReferenceInventoryTests(unittest.TestCase):
    def test_append_and_preserve_distinct_variants_without_mutating(self):
        state = visual.add(visual.empty(), [row()])
        saved = copy.deepcopy(state)
        result = visual.add(state, [row(), row(variant="symbol", sha256="b" * 64)])
        self.assertEqual(len(result["references"]), 2)
        self.assertEqual(state, saved)
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["eventPublicationAllowed"])

    def test_same_image_different_artist_is_detected_not_merged(self):
        result = visual.add(visual.empty(), [row(), row(artistReference="band-b")])
        counts = visual.coverage(result)
        self.assertEqual(counts["artistReferencesWithObservations"], 2)
        self.assertEqual(counts["hashesWithMultipleArtistReferences"], 1)
        self.assertEqual(counts["distinctImageHashes"], 1)

    def test_url_only_observation_is_not_a_downloaded_image(self):
        state = visual.add(visual.empty(), [row(sha256=None)])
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
                visual.add(visual.empty(), [row(**changes)])

    def test_rights_metadata_does_not_authorize_publication(self):
        state = visual.add(visual.empty(), [row(
            rightsStatus="license_documented",
            rightsEvidenceUrl="https://band.example/license")])
        self.assertFalse(state["publicationAllowed"])
        self.assertFalse(visual.coverage(state)["eventPublicationAllowed"])


if __name__ == "__main__":
    unittest.main()
