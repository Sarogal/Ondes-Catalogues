"""Publisher integration: pinned approvals and encyclopedia preview only."""
import copy
import unittest
from unittest.mock import patch

from scripts import concerts_cloud_sync as publisher
from scripts import concert_dynamic_existing_venue as dynamic
from scripts import music_publisher_authenticated_snapshot as snapshot
import test_music_publisher_encyclopedia_event_replay as replay


class PublisherIntegratedMusicPreviewTests(unittest.TestCase):
    def setUp(self):
        self.f = replay.EncyclopediaEventReplayTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.git = self.f.f
        self.approvals = {"schema":publisher.SCHEMA,"approvals":[self.f.signed]}
        self.git.pub.put(snapshot.storage.CATALOGUE_PATH,replay.BASE)
        self.git.public_base = self.git.pub.commit()
        self.git.priv.put("automation/concerts/approved.json",self.approvals)
        self.git.private_base = self.git.priv.commit()
        self.context = self.git.load()
        sources = dict(publisher.NEW_REFERENCE_GEO_SOURCES)
        sources.pop(replay.VENUE_ID,None)
        guard = patch.object(publisher,"NEW_REFERENCE_GEO_SOURCES",sources)
        guard.start()
        self.addCleanup(guard.stop)

    def merge(self, approvals=None, context=True):
        with patch.object(dynamic.official_source,"official_origin",
                   return_value="https://nouveau-domaine-independant.fr/"), \
             patch.object(dynamic,"safe_fetch",return_value=self.f.body):
            return publisher.merge(replay.BASE,replay.BASE,
                  self.approvals if approvals is None else approvals,replay.TODAY,
                  **({"music_snapshot":self.context} if context else {}))

    def test_preview_validates_event_through_existing_publisher(self):
        result, counts = self.merge()
        self.assertEqual(counts["newEvents"],1)
        self.assertEqual(result["events"][-1]["genres"],["heavy metal"])
        self.assertEqual(result["events"][-1]["artistIds"],["new-band"])
        self.assertEqual(self.git.pub.git("status","--porcelain"),"")
        self.assertEqual(self.git.priv.git("status","--porcelain"),"")

    def test_normal_publisher_holds_unactivated_encyclopedia_approval(self):
        _, counts = self.merge(context=False)
        self.assertEqual(counts["newEvents"],0)
        self.assertTrue(counts["held"])

    def test_uncommitted_approval_mutation_is_refused(self):
        bad = copy.deepcopy(self.approvals)
        bad["approvals"][0]["event"]["genres"]=["Black Metal"]
        with self.assertRaises(ValueError):
            self.merge(approvals=bad)

    def test_cli_disallows_publish_mode_with_preview_context(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as output, \
             patch("sys.argv",["publisher","--mode","publish","--output",output,
                              "--music-private-checkout",str(self.git.priv.root)]):
            with self.assertRaisesRegex(ValueError,"preview-only"):
                publisher.main()
