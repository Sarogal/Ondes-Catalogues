"""The transport witness is independent of every private production lane."""
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
WORKFLOW=ROOT/".github/workflows/musicbrainz-renewable-archive-witness.yml"


class RenewableArchiveWitnessTests(unittest.TestCase):
    def setUp(self):
        self.text=WORKFLOW.read_text(encoding="utf-8")

    def test_manual_read_only_public_only(self):
        self.assertIn("workflow_dispatch:",self.text)
        self.assertNotIn("schedule:",self.text)
        self.assertIn("contents: read",self.text)
        self.assertNotIn("contents: write",self.text)
        self.assertNotIn("secrets.",self.text)
        self.assertNotIn("github.token",self.text)
        self.assertNotIn("Sarogal/GrossesOndes",self.text)
        self.assertNotIn("git push",self.text)
        self.assertNotIn("upload-artifact",self.text)
        self.assertIn("persist-credentials: false",self.text)

    def test_uses_same_renewable_bundle_and_pinned_key(self):
        self.assertIn("from scripts import musicbrainz_dated_bundle as bundle",self.text)
        self.assertIn('report=bundle.fetch(root/"archive-witness",root/"archive-witness-keys",clock=clock)',self.text)
        self.assertIn("D5E63B4BDCCE195642948684B8FC2375C777580F",self.text)
        self.assertIn('assert report["archiveAuthenticated"] is True',self.text)
        self.assertIn('assert report["eventPublicationAllowed"] is False',self.text)
        self.assertIn('bundle.fresh_date(report["snapshot"],day)',self.text)
        self.assertNotIn("20261128-001001",self.text)

    def test_never_acquires_production_locks_or_calls_wikidata(self):
        self.assertIn("group: music-renewable-archive-witness",self.text)
        self.assertNotIn("group: ondes-cloud-publication",self.text)
        self.assertNotIn("group: grossesondes-concerts-public-private-intake",self.text)
        self.assertNotIn("music_wikidata_",self.text)
        self.assertNotIn("sourceSha256",self.text)
        self.assertIn("if: always()",self.text)
        cleanup=self.text.split("- name: Nettoyage",1)[1]
        for name in ("archive-witness-result.json","archive-witness-error.log","archive-witness-keyring.log"):
            self.assertIn(name,cleanup)
