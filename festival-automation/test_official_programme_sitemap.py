import unittest
from xml.sax.saxutils import escape

from official_programme_sitemap import discover_programme_urls, programme_urls, MAX_XML

SITE = "https://festival-exemple.fr/"


def sitemap(*urls):
    return ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + "".join("<url><loc>" + escape(url) + "</loc></url>" for url in urls)
            + "</urlset>").encode("utf-8")


class ProgrammeSitemapTests(unittest.TestCase):
    def test_only_same_origin_current_programme_routes(self):
        data = sitemap(SITE + "en/lineup", SITE + "fr/programmation",
                       SITE + "2026/lineup", SITE + "2027/news",
                       "https://other.fr/lineup", SITE + "lineup?token=secret",
                       SITE + "a/../lineup", SITE + "%66r/lineup",
                       SITE + "en/lineup")
        self.assertEqual(programme_urls(SITE, data),
                         [SITE + "en/lineup", SITE + "fr/programmation"])

    def test_reject_entities_index_oversize_and_non_utf8(self):
        for raw in (b'<!DOCTYPE a [<!ENTITY x "test">]><a>&x;</a>',
                    b'<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>',
                    b"x" * (MAX_XML + 1), b"\xff", b"<broken"):
            self.assertEqual(programme_urls(SITE, raw), [])

    def test_one_fixed_endpoint_never_follows_candidate_urls(self):
        calls = []
        def fetch(url):
            calls.append(url)
            return sitemap(SITE + "lineup")
        self.assertEqual(discover_programme_urls(SITE + "fr/", fetch=fetch),
                         [SITE + "lineup"])
        self.assertEqual(calls, [SITE + "sitemap.xml"])
        self.assertEqual(discover_programme_urls("http://festival-exemple.fr/", fetch=fetch), [])
        self.assertEqual(len(calls), 1)


    def test_index_child_rotation_is_bounded_and_stays_same_host(self):
        def index(*urls):
            return ('<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    + "".join("<sitemap><loc>" + escape(u) + "</loc></sitemap>" for u in urls)
                    + "</sitemapindex>").encode("utf-8")
        first, second = SITE + "pages.xml", SITE + "posts.xml"
        root = SITE + "sitemap.xml"
        data = index(first, second, root, "https://other.fr/child.xml",
                     SITE + "a/../child.xml", SITE + "secret.xml?token=x",
                     SITE + "%63hild.xml", SITE + "child.html")
        pages = {root: data, first: sitemap(SITE + "en/lineup"),
                 second: sitemap(SITE + "fr/programmation")}
        calls = []
        def fetch(url):
            calls.append(url)
            return pages[url]
        self.assertEqual(discover_programme_urls(SITE, fetch=fetch, tick=0),
                         [SITE + "en/lineup"])
        self.assertEqual(calls, [root, first])
        calls.clear()
        self.assertEqual(discover_programme_urls(SITE, fetch=fetch, tick=1),
                         [SITE + "fr/programmation"])
        self.assertEqual(calls, [root, second])
        calls.clear()
        pages[first] = index(second)
        self.assertEqual(discover_programme_urls(SITE, fetch=fetch, tick=0), [])
        self.assertEqual(calls, [root, first])

    def test_declared_sitemap_rotates_and_never_leaves_origin(self):
        from official_programme_sitemap import robots_sitemap_urls, MAX_ROBOTS
        first, second = SITE + "pages.xml", SITE + "programme.xml"
        robots = ("User-agent: *\nDisallow: /private/\n"
                  "Sitemap: " + second + "\n"
                  "sitemap: " + first + " # declared map\n"
                  "Sitemap: https://other.fr/map.xml\n"
                  "Sitemap: " + SITE + "private.xml?key=x\n"
                  "Sitemap: " + SITE + "a/../map.xml\n"
                  "Sitemap: " + SITE + "map.xml#fragment\n"
                  "Sitemap: " + SITE + "%6dap.xml\n").encode()
        self.assertEqual(robots_sitemap_urls(SITE, robots), [first, second])
        self.assertEqual(robots_sitemap_urls(SITE, b"x" * (MAX_ROBOTS + 1)), [])
        self.assertEqual(robots_sitemap_urls(SITE, b"\xff"), [])
        pages = {SITE + "robots.txt": robots,
                 first: sitemap(SITE + "en/lineup"),
                 second: sitemap(SITE + "fr/programmation")}
        for tick, expected, route in ((0, first, "en/lineup"),
                                      (1, second, "fr/programmation")):
            calls, diagnostic = [], {}
            def fetch(url):
                calls.append(url)
                return pages[url]
            self.assertEqual(discover_programme_urls(
                SITE, fetch=fetch, tick=tick, diagnostic=diagnostic,
                robots_first=True), [SITE + route])
            self.assertEqual(calls, [SITE + "robots.txt", expected])
            self.assertEqual(diagnostic["outcome"], "DECLARED_ROUTES_FOUND")
            self.assertEqual(diagnostic["xml_reads"] + diagnostic["robots_reads"], 2)
            self.assertNotIn(expected, str(diagnostic))

    def test_declared_sitemap_index_or_missing_robots_never_adds_request(self):
        root = SITE + "robots.txt"
        declared = SITE + "index.xml"
        index = ('<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                 '<sitemap><loc>' + SITE + 'pages.xml</loc></sitemap></sitemapindex>').encode()
        for robots, expected, calls_expected in (
                (None, "ROBOTS_UNAVAILABLE", [root]),
                (b"Sitemap: https://other.fr/map.xml", "ROBOTS_NO_ELIGIBLE_SITEMAP", [root]),
                (("Sitemap: " + declared).encode(), "DECLARED_SITEMAP_NOT_DIRECT", [root, declared])):
            calls, diagnostic = [], {}
            def fetch(url):
                calls.append(url)
                return {root: robots, declared: index}[url]
            self.assertEqual(discover_programme_urls(
                SITE, fetch=fetch, diagnostic=diagnostic, robots_first=True), [])
            self.assertEqual(calls, calls_expected)
            self.assertEqual(diagnostic["outcome"], expected)

    def test_discovery_outcomes_expose_only_counts_and_fixed_codes(self):
        root = SITE + "sitemap.xml"
        child = SITE + "pages.xml"
        index = ('<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                 '<sitemap><loc>' + child + '</loc></sitemap></sitemapindex>').encode()
        for raw, child_raw, expected, reads, children in (
                (None, None, "ROOT_UNAVAILABLE", 1, 0),
                (b"<broken", None, "ROOT_XML_REJECTED", 1, 0),
                (sitemap(SITE + "news"), None, "DIRECT_NO_ROUTES", 1, 0),
                (sitemap(SITE + "lineup"), None, "DIRECT_ROUTES_FOUND", 1, 0),
                (index, None, "CHILD_UNAVAILABLE", 2, 1),
                (index, index, "CHILD_XML_REJECTED", 2, 1),
                (index, sitemap(SITE + "news"), "INDEX_NO_ROUTES", 2, 1),
                (index, sitemap(SITE + "lineup"), "INDEX_ROUTES_FOUND", 2, 1)):
            with self.subTest(expected=expected):
                diagnostic = {}
                calls = []
                def fetch(url):
                    calls.append(url)
                    return {root: raw, child: child_raw}[url]
                discover_programme_urls(SITE, fetch=fetch, diagnostic=diagnostic)
                self.assertEqual(diagnostic, {"outcome": expected,
                    "index_children": children, "xml_reads": reads})
                self.assertEqual(len(calls), reads)
                self.assertNotIn(child, str(diagnostic))


    def test_shadow_policy_distinguishes_sitemap_and_html_agents(self):
        declared = SITE + "programme.xml"
        robots = ("User-agent: GrossesOndesSitemapResearch\n"
                  "Disallow: /programme.xml\n"
                  "User-agent: GrossesOndesOrganizerDomainResearch\n"
                  "Disallow: /fr/programmation\n"
                  "Crawl-delay: 15\n"
                  "Sitemap: " + declared + "\n").encode()
        pages = {SITE + "robots.txt": robots,
                 declared: sitemap(SITE + "en/lineup", SITE + "fr/programmation")}
        calls, diagnostic = [], {}
        def fetch(url):
            calls.append(url)
            return pages[url]
        self.assertEqual(discover_programme_urls(
            SITE, fetch=fetch, diagnostic=diagnostic, robots_first=True),
            [SITE + "en/lineup", SITE + "fr/programmation"])
        self.assertEqual(calls, [SITE + "robots.txt", declared])
        observed = diagnostic["robotsPolicyObservation"]
        self.assertEqual(observed["selectedSitemapOutcome"], "ROBOTS_DISALLOWED")
        self.assertIsNone(observed["selectedSitemapIntervalSeconds"])
        self.assertEqual(observed["rawProgrammeChecks"], 2)
        self.assertEqual(observed["rawProgrammeOutcomes"],
                         {"ROBOTS_ALLOWED_WITH_DELAY": 1, "ROBOTS_DISALLOWED": 1})
        self.assertEqual(observed["rawProgrammeMaxIntervalSeconds"], 15)
        self.assertEqual(observed["additionalNetworkRequests"], 0)
        self.assertNotIn(SITE, str(observed))

    def test_shadow_reports_unavailable_without_guessing_http_status(self):
        diagnostic = {}
        self.assertEqual(discover_programme_urls(
            SITE, fetch=lambda url: None, diagnostic=diagnostic,
            robots_first=True), [])
        observed = diagnostic["robotsPolicyObservation"]
        self.assertEqual(observed["policyOutcome"], "ROBOTS_UNAVAILABLE")
        self.assertIsNone(observed["selectedSitemapOutcome"])
        self.assertEqual(observed["rawProgrammeChecks"], 0)

    def test_invalid_common_policy_does_not_change_legacy_discovery(self):
        declared = SITE + "programme.xml"
        robots = ("<html>invalid policy</html>\nSitemap: " + declared).encode()
        diagnostic = {}
        pages = {SITE + "robots.txt": robots, declared: sitemap(SITE + "lineup")}
        self.assertEqual(discover_programme_urls(
            SITE, fetch=pages.__getitem__, diagnostic=diagnostic, robots_first=True),
            [SITE + "lineup"])
        observed = diagnostic["robotsPolicyObservation"]
        self.assertEqual(observed["policyOutcome"], "ROBOTS_INVALID")
        self.assertEqual(observed["rawProgrammeOutcomes"], {"ROBOTS_INVALID": 1})

    def test_observer_failure_keeps_sitemap_budget_and_result(self):
        from unittest.mock import patch
        declared = SITE + "programme.xml"
        pages = {SITE + "robots.txt": ("Sitemap: " + declared).encode(),
                 declared: sitemap(SITE + "lineup")}
        diagnostic, calls = {}, []
        def fetch(url):
            calls.append(url)
            return pages[url]
        with patch("official_programme_sitemap.parse_policy", side_effect=ValueError("test")):
            self.assertEqual(discover_programme_urls(
                SITE, fetch=fetch, diagnostic=diagnostic, robots_first=True),
                [SITE + "lineup"])
        self.assertEqual(calls, [SITE + "robots.txt", declared])
        self.assertEqual(diagnostic["robotsPolicyObservation"]["policyOutcome"],
                         "ROBOTS_OBSERVATION_UNAVAILABLE")


    def test_competitor_is_excluded_before_sitemap_or_robots_reader(self):
        from unittest.mock import Mock, patch
        from official_programme_sitemap import read_sitemap, sitemap_url, valid_xml_url
        for host in ("sueurdemetal.com", "www.sueurdemetal.com",
                     "agenda.sueurdemetal.com"):
            site = "https://" + host + "/"
            fetch = Mock()
            self.assertIsNone(sitemap_url(site))
            self.assertFalse(valid_xml_url(site + "sitemap.xml"))
            for robots_first in (True, False):
                self.assertEqual(discover_programme_urls(
                    site, fetch=fetch, robots_first=robots_first), [])
            fetch.assert_not_called()
            with patch("official_programme_sitemap.DNSPinnedHTTPSConnection") as conn:
                for path in ("robots.txt", "sitemap.xml"):
                    with self.assertRaises(ValueError):
                        read_sitemap(site + path)
                conn.assert_not_called()
        self.assertEqual(sitemap_url(SITE), SITE + "sitemap.xml")


    def test_opt_in_pacing_waits_short_delay_and_keeps_two_reads(self):
        from ondes_robots_policy import PacedPolicy
        declared = SITE + "programme.xml"
        robots = ("User-agent: *\nCrawl-delay: 3\nSitemap: " + declared).encode()
        now = [100.0]
        waits, calls, diagnostic = [], [], {}
        def sleep(seconds):
            waits.append(seconds)
            now[0] += seconds
        def fetch(url):
            calls.append((url, now[0]))
            return robots if url.endswith("/robots.txt") else sitemap(SITE + "lineup")
        self.assertEqual(discover_programme_urls(
            SITE, fetch=fetch, diagnostic=diagnostic, robots_first=True,
            enforce_declared_policy=True,
            pacing_factory=lambda policy: PacedPolicy(policy, clock=lambda: now[0],
                                                       sleeper=sleep)), [SITE + "lineup"])
        self.assertEqual(waits, [3])
        self.assertEqual(calls, [(SITE + "robots.txt", 100), (declared, 103)])
        self.assertEqual(diagnostic["declaredPolicyDecision"],
                         {"outcome": "ROBOTS_ALLOWED_WITH_DELAY", "allowed": True})

    def test_opt_in_long_delay_reports_temporary_retry_without_xml_read(self):
        from ondes_robots_policy import PacedPolicy
        declared = SITE + "programme.xml"
        robots = ("User-agent: *\nCrawl-delay: 30\nSitemap: " + declared).encode()
        calls, diagnostic = [], {}
        def fetch(url):
            calls.append(url)
            return robots
        def unexpected_sleep(seconds):
            self.fail("long delay must not sleep")
        self.assertEqual(discover_programme_urls(
            SITE, fetch=fetch, diagnostic=diagnostic, robots_first=True,
            enforce_declared_policy=True,
            pacing_factory=lambda policy: PacedPolicy(policy, clock=lambda: 100,
                                                       sleeper=unexpected_sleep)), [])
        self.assertEqual(calls, [SITE + "robots.txt"])
        self.assertEqual(diagnostic["xml_reads"], 0)
        self.assertEqual(diagnostic["outcome"], "DECLARED_SITEMAP_CADENCE_DEFERRED")
        self.assertEqual(diagnostic["declaredPolicyDecision"]["retryAfterSeconds"], 30)

    def test_opt_in_selects_permitted_declared_alternative_without_extra_read(self):
        first, second = SITE + "blocked.xml", SITE + "programme.xml"
        robots = ("User-agent: *\nDisallow: /blocked.xml\nSitemap: " + first
                  + "\nSitemap: " + second).encode()
        calls, diagnostic = [], {}
        def fetch(url):
            calls.append(url)
            return robots if url.endswith("/robots.txt") else sitemap(SITE + "lineup")
        self.assertEqual(discover_programme_urls(
            SITE, fetch=fetch, diagnostic=diagnostic, robots_first=True,
            enforce_declared_policy=True), [SITE + "lineup"])
        self.assertEqual(calls, [SITE + "robots.txt", second])
        self.assertEqual(diagnostic["declaredPolicyDecision"]["outcome"], "ROBOTS_ALLOWED")

    def test_opt_in_all_disallowed_has_no_retry_or_xml_request(self):
        declared = SITE + "programme.xml"
        robots = ("User-agent: *\nDisallow: /programme.xml\nSitemap: " + declared).encode()
        calls, diagnostic = [], {}
        def fetch(url):
            calls.append(url)
            return robots
        self.assertEqual(discover_programme_urls(
            SITE, fetch=fetch, diagnostic=diagnostic, robots_first=True,
            enforce_declared_policy=True), [])
        self.assertEqual(calls, [SITE + "robots.txt"])
        self.assertEqual(diagnostic["xml_reads"], 0)
        self.assertEqual(diagnostic["outcome"], "DECLARED_SITEMAP_POLICY_HELD")
        self.assertNotIn("retryAfterSeconds", diagnostic["declaredPolicyDecision"])

    def test_opt_in_not_available_for_unobserved_root_lane(self):
        from unittest.mock import Mock
        fetch = Mock()
        self.assertEqual(discover_programme_urls(
            SITE, fetch=fetch, enforce_declared_policy=True), [])
        fetch.assert_not_called()
