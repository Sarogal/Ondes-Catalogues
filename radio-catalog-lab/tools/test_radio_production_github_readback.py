import unittest
from unittest.mock import Mock
from radio_production_github_readback import ProductionReadback, ProductionJSONReader, REF
from radio_daily_github_readback import GitHubReadback
from radio_daily_github_json_reader import GitHubJSONReader, BASE
from radio_daily_git_lab_transport import REF as LAB_REF, ZERO
from radio_daily_github_transfer_contract import DESTINATION


class ProductionGitHubReadbackTests(unittest.TestCase):
    def test_exact_production_ref(self):
        sha="a"*40
        reader=Mock(return_value=(200,{"ref":REF,"object":{"type":"commit","sha":sha}}))
        self.assertEqual(ProductionReadback(reader).read_head(DESTINATION,REF),sha)
        self.assertTrue(reader.call_args.args[0].endswith("/git/ref/heads/radio-catalog-production"))

    def test_production_reader_refuses_lab_and_foreign_destination(self):
        reader=Mock()
        r=ProductionReadback(reader)
        for destination,ref in ((DESTINATION,LAB_REF),("https://example.org/repo.git",REF)):
            with self.assertRaises(ValueError):
                r.read_head(destination,ref)
        reader.assert_not_called()

    def test_lab_reader_still_refuses_production(self):
        reader=Mock()
        with self.assertRaises(ValueError):
            GitHubReadback(reader).read_head(DESTINATION,REF)
        reader.assert_not_called()

    def test_absence_only_from_404(self):
        self.assertEqual(ProductionReadback(lambda *a:(404,{})).read_head(DESTINATION,REF),ZERO)
        with self.assertRaises(ValueError):
            ProductionReadback(lambda *a:(403,{})).read_head(DESTINATION,REF)

    def test_production_https_reader_ref_isolation(self):
        r=ProductionJSONReader()
        with self.assertRaises(ValueError):
            r("https://api.github.com"+BASE+"/git/ref/"+LAB_REF.removeprefix("refs/"),16384)
        self.assertEqual(r.calls,0)

    def test_lab_https_reader_ref_isolation(self):
        r=GitHubJSONReader()
        with self.assertRaises(ValueError):
            r("https://api.github.com"+BASE+"/git/ref/"+REF.removeprefix("refs/"),16384)
        self.assertEqual(r.calls,0)
