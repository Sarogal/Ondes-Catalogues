"""Offline selection and persistence contract for declared sitemap retries."""
import json
import unittest

from declared_sitemap_retry_queue import SitemapRetryQueue, SCHEMA
from official_programme_sitemap import (
    DeclaredSitemapRetry, discover_programme_urls, RETRY_TTL_SECONDS,
)

A = "https://rockfest.fr/"
B = "https://punkfest.fr/"
C = "https://thirdfest.fr/"


class SitemapRetryQueueTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.clock = lambda: self.now
        self.sites = [A, B, C]

    def record(self, site, delay=30, at=1000):
        selected = site + "programme.xml"
        robots = ("User-agent: *\nCrawl-delay: " + str(delay)
                  + "\nSitemap: " + selected).encode()
        retry = DeclaredSitemapRetry(wall_clock=self.clock)
        retry.remember(site, robots, selected, at)
        return retry.export(site)

    def queue(self, *rows, sites=None):
        return SitemapRetryQueue(
            {"schema": SCHEMA, "publicationAllowed": False, "records": list(rows)},
            self.sites if sites is None else sites, clock=self.clock)

    def test_premature_retry_consumes_no_slot_and_due_retry_preserves_fresh_work(self):
        queue = self.queue(self.record(A), self.record(B))
        self.assertEqual(queue.plan([A, B, C]), [(C, False)])
        self.assertEqual(queue.summary()["waiting"], 2)
        self.now += 31
        self.assertEqual(queue.plan([A, B, C]), [(B, True), (C, False)])
        self.assertEqual(queue.summary()["due"], 2)

    def test_single_slot_alternates_and_oldest_due_first(self):
        self.now = 1040
        queue = self.queue(self.record(A, at=990), self.record(B))
        self.assertEqual(queue.plan([C], limit=1, tick=0), [(A, True)])
        self.assertEqual(queue.plan([C], limit=1, tick=1), [(C, False)])
        self.assertEqual(queue.plan([], limit=2), [(A, True), (B, True)])
        self.assertEqual(queue.plan([C], limit=0), [])

    def test_roundtrip_resume_consumes_checkpoint_without_reading_robots_again(self):
        record = self.record(A)
        queue = self.queue(record)
        saved = json.loads(json.dumps(queue.export_private()))
        self.now = 1031
        queue = SitemapRetryQueue(saved, self.sites, clock=self.clock)
        retry = queue.checkpoint(A)
        calls = []
        def fetch(url):
            calls.append(url)
            return (b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    b'<url><loc>https://rockfest.fr/lineup</loc></url></urlset>')
        routes = discover_programme_urls(A, fetch=fetch, robots_first=True,
                                         enforce_declared_policy=True, retry=retry)
        self.assertEqual(routes, [A + "lineup"])
        self.assertEqual(calls, [A + "programme.xml"])
        queue.update(A, retry)
        self.assertEqual(queue.summary()["pending"], 0)

    def test_unsigned_duplicate_expired_and_unusable_records_do_not_hold_rotation(self):
        record = self.record(A)
        queue = self.queue(record, record, self.record(B), sites=[A, C])
        self.assertEqual(queue.summary()["invalidated"], 3)
        self.assertEqual(queue.plan([A, B, C]), [(A, False), (C, False)])
        queue = self.queue(self.record(A, delay=RETRY_TTL_SECONDS))
        self.assertEqual(queue.summary()["pending"], 0)
        self.assertEqual(queue.plan([A]), [(A, False)])
        queue = self.queue(record)
        self.now += RETRY_TTL_SECONDS
        self.assertEqual(queue.plan([A]), [(A, False)])
        self.assertEqual(queue.summary()["invalidated"], 1)

    def test_summary_is_not_a_private_checkpoint_and_updates_are_bounded(self):
        queue = self.queue()
        retry = DeclaredSitemapRetry(self.record(A), wall_clock=self.clock)
        queue.update(A, retry)
        self.assertEqual(queue.summary()["pending"], 1)
        self.assertNotIn("rockfest", str(queue.summary()))
        self.assertNotIn("body", queue.summary())
        with self.assertRaises(ValueError):
            queue.checkpoint("https://unknown.fr/")
        with self.assertRaises(ValueError):
            queue.plan([C], limit=3)
        sites = ["https://fest" + str(i) + ".fr/" for i in range(65)]
        queue = self.queue(sites=sites)
        for site in sites:
            queue.update(site, DeclaredSitemapRetry(
                self.record(site), wall_clock=self.clock))
        self.assertEqual(queue.summary()["pending"], 64)
        self.assertEqual(queue.summary()["overflow"], 1)
        self.assertEqual(len(queue.export_private()["records"]), 64)


if __name__ == "__main__":
    unittest.main()
