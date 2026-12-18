import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "automation" / "common"))
from ondes_robots_policy import (parse_policy, excluded_source, retired_source,
                                retire_catalogue_links, MAX_BYTES, MAX_RULE)

ROOT = "https://festival-exemple.fr/"
AGENT = "GrossesOndesConcertWatch/0.1 (discovery only)"


class CommonRobotsPolicyTests(unittest.TestCase):
    def verdict(self, body, path="", status=200, agent=AGENT):
        return parse_policy(ROOT + "robots.txt", status, body).verdict(agent, ROOT + path)

    def test_absence_and_valid_no_rules(self):
        for body in (b"", b" ", b"# comment", b"\xef\xbb\xbf\n"):
            self.assertEqual(self.verdict(body)["outcome"], "ROBOTS_EMPTY_ALLOWED")
            self.assertTrue(self.verdict(body)["allowed"])
        self.assertTrue(self.verdict(None, status=404)["allowed"])
        self.assertTrue(self.verdict(b"Sitemap: https://cdn.example.org/sitemap.xml")["allowed"])
        self.assertTrue(self.verdict(b"User-agent: OtherBot\nDisallow: /")["allowed"])
        self.assertTrue(self.verdict(b"User-agent: *\nDisallow:")["allowed"])

    def test_explicit_and_unavailable_holds(self):
        for status in (301, 302, 401, 403, 429, 500, 503, None):
            self.assertFalse(self.verdict(b"", status=status)["allowed"])
        for body in (None, b"<html>not robots</html>", b"Disallow: /",
                     b"Sitemap: not-a-url", b"\x00", b"\xff", b" " * (MAX_BYTES + 1),
                     b"User-agent: *\nDisallow: /" + b"x" * MAX_RULE):
            self.assertFalse(self.verdict(body)["allowed"])

    def test_longest_rule_and_equal_allow(self):
        body = b"User-agent: *\nDisallow: /\nAllow: /agenda/\nDisallow: /agenda/prive/\nAllow: /agenda/prive/exemple\nDisallow: /agenda/prive/exemple"
        for path, want in (("", False), ("agenda/a", True), ("agenda/prive/a", False),
                           ("agenda/prive/exemple", True)):
            self.assertEqual(self.verdict(body, path)["allowed"], want)

    def test_merge_specific_groups_and_ignore_other_agents(self):
        body = b"User-agent: *\nDisallow: /\nUser-agent: GrossesOndesConcertWatch\nAllow: /\nUser-agent: OtherBot\nDisallow: /\nUser-agent: grossesondesconcertwatch\nDisallow: /private/"
        self.assertTrue(self.verdict(body, "public")["allowed"])
        self.assertFalse(self.verdict(body, "private/a")["allowed"])
        self.assertFalse(self.verdict(body, "public", agent="OtherBot")["allowed"])
        self.assertFalse(self.verdict(body, "public", agent="Unspecified")["allowed"])

    def test_wildcards_end_anchor_and_encoded_paths(self):
        body = b"User-agent: *\nDisallow: /*.pdf$\nDisallow: /search?*\nDisallow: /pr%69vate\nDisallow: /caf%C3%A9"
        for path, want in (("x/report.pdf", False), ("x/report.pdf?x=1", True),
                           ("search?q=foo", False), ("private/a", False),
                           ("pr%69vate", False), ("caf%C3%A9", False),
                           ("caf\u00e9", False), ("public", True)):
            self.assertEqual(self.verdict(body, path)["allowed"], want, path)
        self.assertFalse(self.verdict(body, "bad%zz")["allowed"])

    def test_source_exclusion_and_origin_binding(self):
        for url in ("https://sueurdemetal.com/", "https://www.sueurdemetal.com/",
                    "https://agenda.sueurdemetal.com/", "https://sueurdemetal.com./"):
            self.assertTrue(excluded_source(url))
            self.assertFalse(parse_policy(url, 404, None).can_fetch(AGENT, url))
        self.assertFalse(excluded_source("https://sueurdemetal.com.example.org/"))
        policy = parse_policy(ROOT, 200, b"")
        self.assertTrue(policy.can_fetch(AGENT, ROOT + "agenda"))
        for url in ("https://www.festival-exemple.fr/", "http://festival-exemple.fr/",
                    "https://festival-exemple.fr:444/", "https://other.fr/"):
            self.assertFalse(policy.can_fetch(AGENT, url))

    def test_delay_is_held_only_for_applicable_group(self):
        body = b"User-agent: *\nAllow: /\nUser-agent: OtherBot\nCrawl-delay: 10\nAllow: /"
        self.assertTrue(self.verdict(body)["allowed"])
        self.assertEqual(self.verdict(body, agent="OtherBot")["outcome"], "ROBOTS_CRAWL_DELAY_HELD")
        self.assertFalse(self.verdict(b"User-agent: *\nRequest-rate: 1/10")["allowed"])


    def test_numeric_cadence_is_opt_in_and_conservative(self):
        for body, seconds in (
            (b"User-agent: *\nCrawl-delay: 2.5", 3),
            (b"User-agent: *\nRequest-rate: 2/5", 3),
            (b"User-agent: *\nCrawl-delay: 1\nRequest-rate: 1/5", 5),
            (b"User-agent: *\nCrawl-delay: 0", 0),
        ):
            policy = parse_policy(ROOT, 200, body)
            result = policy.verdict(AGENT, ROOT, pacing=True)
            self.assertTrue(result["allowed"])
            self.assertEqual(result.get("minimum_interval_seconds", 0), seconds)
            self.assertEqual(policy.can_fetch(AGENT, ROOT), seconds == 0)
        for body in (b"User-agent: *\nCrawl-delay: nonsense",
                     b"User-agent: *\nRequest-rate: 0/10",
                     b"User-agent: *\nCrawl-delay: 99999",
                     b"User-agent: *\nCrawl-delay: 2\nDisallow: /"):
            self.assertFalse(parse_policy(ROOT, 200, body).verdict(AGENT, ROOT, pacing=True)["allowed"])

    def test_pacing_budget_and_reuse(self):
        from ondes_robots_policy import PacedPolicy
        now = [100.0]
        waits = []
        def sleep(seconds):
            waits.append(seconds)
            now[0] += seconds
        paced = PacedPolicy(parse_policy(ROOT, 200, b"User-agent: *\nCrawl-delay: 5"),
                           clock=lambda: now[0], sleeper=sleep)
        for _ in range(2):
            self.assertTrue(paced.before_fetch(AGENT, ROOT)["allowed"])
            paced.completed()
        self.assertEqual(waits, [5, 5])
        self.assertEqual(paced.before_fetch(AGENT, ROOT),
                         {"outcome": "ROBOTS_DELAY_DEFERRED", "allowed": False, "retry_after_seconds": 5})
        now[0] += 5
        self.assertTrue(paced.before_fetch(AGENT, ROOT)["allowed"])
        paced.completed()
        self.assertEqual(waits, [5, 5])

    def test_delay_never_sleeps_on_excluded_path_or_long_interval(self):
        from ondes_robots_policy import PacedPolicy
        def no_sleep(seconds):
            self.fail("No sleep permitted")
        p = PacedPolicy(parse_policy(ROOT, 200, b"User-agent: *\nCrawl-delay: 30\nDisallow: /private"),
                       clock=lambda: 0, sleeper=no_sleep)
        self.assertEqual(p.before_fetch(AGENT, ROOT)["outcome"], "ROBOTS_DELAY_DEFERRED")
        self.assertEqual(p.before_fetch(AGENT, ROOT + "private")["outcome"], "ROBOTS_DISALLOWED")



    def test_retired_source_blocks_real_subdomains_but_not_lookalikes(self):
        for url in ("https://kiosqnrock.fr/", "https://www.kiosqnrock.fr/",
                    "http://agenda.kiosqnrock.fr/2027", "https://KIOSQNROCK.FR./"):
            self.assertTrue(retired_source(url))
            self.assertTrue(excluded_source(url))
            self.assertEqual(parse_policy(url, 404, b"").verdict(AGENT, url)["allowed"], False)
        for url in ("https://kiosqnrock.fr.example.org/", "https://notkiosqnrock.fr/",
                    "https://sueurdemetal.com/", "https://www.tourisme-gers.com/"):
            self.assertFalse(retired_source(url))
        self.assertTrue(excluded_source("https://sueurdemetal.com/"))

    def test_retired_link_removal_is_idempotent_and_preserves_other_evidence(self):
        from copy import deepcopy
        source = "https://www.tourisme-gers.com/fete-manifestation/festival-kiosqnrock/"
        row = {"slug": "fixture", "name": "Fixture", "startDate": "2027-08-05",
               "endDate": "2027-08-07", "lat": 43.5, "lon": 0.4,
               "officialSite": "https://kiosqnrock.fr/", "source": source,
               "auditSources": [source, "http://www.kiosqnrock.fr/old"],
               "lineup": ["Band A"], "price": "Gratuit", "status": "Confirmé"}
        original = {"schema": 1, "festivals": [row, {"slug": "other",
                    "officialSite": "https://kiosqnrock.fr.example.org/"}]}
        before = deepcopy(original)
        result, changes = retire_catalogue_links(original)
        self.assertEqual(original, before)
        expected = deepcopy(before)
        expected["festivals"][0]["officialSite"] = None
        expected["festivals"][0]["auditSources"] = [source]
        self.assertEqual(result, expected)
        self.assertEqual(changes, [{"slug": "fixture", "fields": ["auditSources", "officialSite"]}])
        self.assertEqual(retire_catalogue_links(result), (result, []))

    def test_retired_source_is_rejected_before_dns(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "festival-automation"))
        from dns_pinned_https import safe_public_url, resolve_global_ips
        from unittest.mock import Mock
        resolver = Mock()
        self.assertIsNone(safe_public_url("https://www.kiosqnrock.fr/"))
        self.assertEqual(safe_public_url("https://www.tourisme-gers.com/"),
                         "https://www.tourisme-gers.com/")
        with self.assertRaises(ValueError):
            resolve_global_ips("kiosqnrock.fr", resolver=resolver)
        resolver.assert_not_called()


if __name__ == "__main__":
    unittest.main()
