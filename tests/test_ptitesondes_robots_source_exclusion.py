"""Offline regression tests for shared P'tites Ondes web-source exclusion."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ptitesondes_dynamic_municipal_source_links import _safe_url
from ptitesondes_unlisted_source_safe_recheck import read_unknown_https
from ptitesondes_municipal_official_page_reader import read_official_html
from ptitesondes_place_preflight import safe_host, pinned_get


class PtitesOndesEditorialExclusionTests(unittest.TestCase):
    def test_discovery_and_unknown_html_exclude_before_dns(self):
        for host in ("sueurdemetal.com", "www.sueurdemetal.com",
                     "agenda.sueurdemetal.com", "SUEURDEMETAL.COM"):
            url = "https://" + host + "/agenda"
            self.assertIsNone(_safe_url(url))
            resolver, connection = Mock(), Mock()
            with self.assertRaises(ValueError):
                read_unknown_https(url, resolver=resolver,
                                   connection_factory=connection)
            resolver.assert_not_called()
            connection.assert_not_called()

    def test_municipal_reader_excludes_before_injected_opener(self):
        opener = Mock()
        for host in ("sueurdemetal.com", "agenda.sueurdemetal.com"):
            with self.assertRaises(ValueError):
                read_official_html("https://" + host + "/agenda", opener=opener)
        opener.assert_not_called()

    def test_permanent_place_preflight_excludes_before_network(self):
        for host in ("sueurdemetal.com", "agenda.sueurdemetal.com"):
            url = "https://" + host + "/agenda"
            with patch("ptitesondes_place_preflight.build_opener") as opener:
                with self.assertRaises(ValueError):
                    safe_host(url)
                with self.assertRaises(ValueError):
                    pinned_get(url, host, 1000)
                opener.assert_not_called()

    def test_ordinary_sources_and_relative_paths_remain_available(self):
        site = "https://theatre-famille.fr/"
        self.assertEqual(_safe_url("agenda", base=site), site + "agenda")
        self.assertEqual(_safe_url(site + "agenda?date=2027"), site + "agenda?date=2027")
        self.assertEqual(safe_host(site + "agenda"), "theatre-famille.fr")
        unrelated = "https://sueurdemetal.com.other.fr/agenda"
        self.assertEqual(_safe_url(unrelated), unrelated)
        self.assertEqual(safe_host(unrelated), "sueurdemetal.com.other.fr")


if __name__ == "__main__":
    unittest.main()
