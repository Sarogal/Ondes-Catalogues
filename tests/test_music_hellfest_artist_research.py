import datetime as dt
import unittest
from automation.concerts import hellfest_artist_research as h

DAY = dt.date(2026, 12, 19)
NAMES = ["Example One", "Example Two", "Example Three", "Example Four"]
FEST = dict(slug="hellfest", status="Confirmé", officialSite="https://hellfest.fr/",
            startDate="2027-06-17", endDate="2027-06-20", lineup=NAMES)
INDEX = '<p>Hellfest 2027</p><h1>Line-Up</h1>' + "".join(
    f'<a href="/artiste/band-{i}">{name}</a>' for i, name in enumerate(NAMES))
PAGE = '<h1>{}</h1><p>PUNK ROCK</p><p>CANADA</p><p>jeudi 17 juin</p><p>MAINSTAGE 1</p><img src="/photo.jpg">'


class HellfestResearch(unittest.TestCase):
    def test_rotation_and_hold(self):
        calls = []
        def fetch(url, **kwargs):
            calls.append(url)
            if url == h.audit.PROGRAMME:
                return INDEX
            return PAGE.format(NAMES[int(url[-1])])
        state = {}
        self.assertEqual(h.batch(state, FEST, DAY, fetch), 3)
        self.assertEqual(len(calls), 4)
        self.assertEqual(h.batch(state, FEST, DAY, fetch), 0)
        self.assertEqual(len(calls), 4)
        self.assertEqual(h.batch(state, FEST, DAY + dt.timedelta(days=1), fetch), 3)
        self.assertEqual(len(state[h.live.FIELD]), 4)
        self.assertTrue(all("logoUrls" not in row for row in state[h.live.FIELD]))

    def test_failure_stops_and_does_not_repeat(self):
        calls = []
        def fetch(url, **kwargs):
            calls.append(url)
            if url == h.audit.PROGRAMME:
                return INDEX
            raise ValueError("service held")
        state = {}
        for _ in range(2):
            self.assertEqual(h.batch(state, FEST, DAY, fetch), 0)
        self.assertEqual(len(calls), 2)

    def test_wrong_day_or_artist(self):
        for html in (PAGE.format("Other"), PAGE.format(NAMES[0]).replace("17 juin", "21 juin")):
            self.assertIsNone(h.profile(html, NAMES[0], "https://hellfest.fr/artiste/band-0",
                dt.date(2027, 6, 17), dt.date(2027, 6, 20), DAY))


class RenderedBatch(unittest.TestCase):
    def test_browser_reads_reviewed_index_and_profiles(self):
        calls = []
        def render(url):
            calls.append(url)
            if url == h.audit.PROGRAMME:
                return INDEX
            return PAGE.format(NAMES[int(url[-1])])
        state = {}
        self.assertEqual(h.batch(state, FEST, DAY, h.audit.browser_fetcher(render, RuntimeError)), 3)
        self.assertEqual(len(calls), 4)
        self.assertEqual(state[h.CURSOR]["matchingLinks"], 4)

    def test_index_failure_is_distinguishable_and_private(self):
        class Held(Exception):
            reason = "http_429"
        def render(url):
            raise Held("do not record this")
        state = {}
        fetch = h.audit.browser_fetcher(render, Held)
        self.assertEqual(h.batch(state, FEST, DAY, fetch), 0)
        self.assertEqual(state[h.CURSOR]["reason"], "http_429")
        self.assertEqual(state[h.CURSOR]["failedStage"], "index_transport")
        self.assertNotIn("do not record", str(state))
        self.assertEqual(h.batch(state, FEST, DAY, lambda *a, **k: self.fail()), 0)
        state = {}
        h.batch(state, FEST, DAY, lambda *a, **k: "<main>Unknown</main>")
        self.assertEqual(state[h.CURSOR]["failedStage"], "index_structure")
        self.assertEqual(state[h.CURSOR]["reason"], "unrecognized_structure")
