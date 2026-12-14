import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "automation" / "common"))
from ondes_robots_policy import parse_policy, excluded_source, MAX_BYTES, MAX_RULE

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


if __name__ == "__main__":
    unittest.main()
