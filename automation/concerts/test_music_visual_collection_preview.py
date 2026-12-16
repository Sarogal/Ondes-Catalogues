"""Private collection planner: no remote calls or source downloads."""
import unittest
from unittest.mock import Mock, patch

import music_visual_collection_preview as preview
import music_visual_asset_storage as storage
import music_visual_library_view as view
import test_music_visual_library_view as fixture
import test_music_visual_asset_storage as gitfixture
from test_music_visual_asset_intake import Image, sample


class CollectionPreviewTests(unittest.TestCase):
    def inputs(self):
        args = fixture.fixtures()
        args[1]["visualReferences"]["references"][0]["imageUrl"] = fixture.URL+"logo.png"
        return args

    def plan(self, args, reader=None, authorized=True):
        return preview.plan(*args, today=fixture.DAY,
                            read_asset=reader or Mock(return_value=None),
                            private_use_authorized=authorized)

    def test_select_one_missing_and_no_authorization_has_no_selection(self):
        args = self.inputs()
        report = self.plan(args)
        self.assertEqual(report["readyReferences"], 2)
        self.assertEqual(report["missingReferences"], 2)
        self.assertIsNotNone(report["selected"])
        self.assertFalse(report["networkAllowed"])
        self.assertFalse(report["eventPublicationAllowed"])
        denied = self.plan(args, authorized=False)
        self.assertEqual(denied["authorizationRequired"],2)
        self.assertIsNone(denied["selected"])

    def test_restricted_and_revoked_never_selected(self):
        args = self.inputs()
        args[1]["visualReferences"]["references"][0]["rightsStatus"] = "restricted"
        args[3]["admissions"]["artists"].pop(fixture.Q)
        reader = Mock(return_value=None)
        report = self.plan(args,reader)
        self.assertEqual(report["restrictedReferences"],1)
        self.assertIsNone(report["selected"])
        reader.assert_not_called()

    def test_unsupported_format_and_invalid_existing_record(self):
        args = self.inputs()
        args[1]["visualReferences"]["references"][0]["imageUrl"] = fixture.URL+"logo.gif"
        report = self.plan(args)
        self.assertEqual(report["unsupportedReferences"],1)
        self.assertEqual(report["readyReferences"],1)
        corrupt = self.plan(args,Mock(return_value=b"{}"))
        self.assertEqual(corrupt["invalidStoredReferences"],2)
        self.assertIsNone(corrupt["selected"])

    @unittest.skipUnless(Image is not None, "Pillow required for original bytes")
    def test_stored_original_count_and_next_missing_group(self):
        fixture_git = gitfixture.VisualAssetStorageTests()
        fixture_git.setUp()
        try:
            fixture_git.prepare(sample(),"write")
            fixture_git.commit()
            report = self.plan(fixture_git.args, lambda path: storage._committed(
                fixture_git.repo, fixture_git.base, path))
            self.assertEqual(report["storedOriginalsIntegrityChecked"],1)
            self.assertEqual(report["artistsWithStoredOriginals"],1)
            self.assertEqual(report["missingReferences"],1)
            self.assertEqual(report["selected"]["reference"]["artistSource"],"international")
            self.assertEqual(fixture_git.git("status","--porcelain"),"")
        finally:
            fixture_git.doCleanups()
