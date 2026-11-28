import tempfile
import subprocess
from pathlib import Path
from radio_daily_git_lab_transport import LocalGitLabTransport
from radio_production_deterministic_stage import stage_initial
import unittest
import test_radio_production_local_publication as fixtures

class ProductionDeterministicStageTests(unittest.TestCase):
    setUp=fixtures.ProductionLocalPublicationTests.setUp
    def test_two_fresh_repositories_produce_identical_commits(self):
        one=stage_initial(LocalGitLabTransport(self.repo),self.pointer,self.body,self.objects,anchor=self.anchor)
        with tempfile.TemporaryDirectory() as tmp:
            repo=Path(tmp)/"other.git"
            subprocess.run(["git","init","--bare","--object-format=sha1",str(repo)],check=True,capture_output=True)
            two=stage_initial(LocalGitLabTransport(repo),self.pointer,self.body,self.objects,anchor=self.anchor)
        self.assertEqual(one,two)
        self.assertEqual(len(set(one)),2)
