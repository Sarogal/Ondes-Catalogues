import unittest
from datetime import date
from scripts.music_wacken_archive_preview import preview

TODAY = date(2026, 12, 23)
URL = "https://www.wacken.com/en/news-details/example/"

class WackenPreviewTests(unittest.TestCase):
    def test_preview_never_admits_or_authenticates(self):
        result = preview(URL, 2019, TODAY, TODAY, b"fixture", ["Band", "Band", "BAND"])
        self.assertEqual(len(result["rows"]), 2)
        for key in ("sourceAuthenticated", "labelsVerifiedAgainstDocument", "performanceVerified", "publicationAllowed"):
            self.assertIs(result[key], False)
        self.assertEqual(result["approvalsProposed"], 0)
        self.assertTrue(all(row["requiresIdentityReview"] for row in result["rows"]))

    def test_rejects_bad_sources_and_inputs(self):
        for url in (URL + "?x=1", "https://evil.example/en/news-details/example/", URL.replace("https:", "http:")):
            with self.assertRaises(ValueError):
                preview(url, 2019, TODAY, TODAY, b"fixture", ["Band"])
        for labels in ([], ["Band"] * 501, [" Band"], [None]):
            with self.assertRaises(ValueError):
                preview(URL, 2019, TODAY, TODAY, b"fixture", labels)
        with self.assertRaises(ValueError):
            preview(URL, 1989, TODAY, TODAY, b"fixture", ["Band"])
