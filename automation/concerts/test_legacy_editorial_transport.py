"""The competitor is never requested by the legacy transport."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import discover


class LegacyEditorialTransportTests(unittest.TestCase):
    def test_exclusion_precedes_robots_cache_or_network(self):
        for host in ("sueurdemetal.com", "www.sueurdemetal.com",
                     "agenda.sueurdemetal.com"):
            url = "https://" + host + "/agenda/"
            with patch.object(discover.urllib.request, "build_opener") as opener:
                self.assertFalse(discover.robots_allow(url, {"https://" + host: True}))
                with self.assertRaisesRegex(ValueError, "editorial collection"):
                    discover.download(url)
                opener.assert_not_called()

    def test_redirect_is_blocked_before_following(self):
        handler = discover.EditorialRedirectHandler()
        request = Request("https://rockfest.fr/")
        with self.assertRaisesRegex(ValueError, "editorial collection"):
            handler.redirect_request(request, None, 302, "Found", {},
                                     "https://www.sueurdemetal.com/agenda/")
        allowed = handler.redirect_request(request, None, 302, "Found", {},
                                           "https://rockfest.fr/programme")
        self.assertEqual(allowed.full_url, "https://rockfest.fr/programme")

    def test_authorized_legacy_robots_semantics_unchanged(self):
        url = "https://rockfest.fr/programme"
        cache = {}
        with patch.object(discover, "download",
                          return_value=("User-agent: *\nDisallow: /private",
                                        "https://rockfest.fr/robots.txt")) as fetch:
            self.assertTrue(discover.robots_allow(url, cache))
            self.assertFalse(discover.robots_allow("https://rockfest.fr/private", cache))
            fetch.assert_called_once_with("https://rockfest.fr/robots.txt",
                                          timeout=7, cap=150_000)


if __name__ == "__main__":
    unittest.main()
