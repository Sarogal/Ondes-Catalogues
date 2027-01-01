"""Offline Party.San adapter contract: organizer links, cancellations, no admission."""
import datetime as dt
import unittest

from scripts import music_festival_archive_engine as engine
from scripts import music_festival_archive_production as prod

DAY = dt.date(2027, 1, 1)
ROOT = "https://www.party-san.de/en/history"
CONFIG = {"schema":engine.CONFIG_SCHEMA,"festivals":[
    {"slug":"party-san","name":"Party.San Metal Open Air","country":"Germany",
     "adapter":"party-san-history"}]}
HISTORY = {"schema":2,"knownFestivals":[]}


def band(name, status, style="Death Metal"):
    return ('<h3><a href="/band/example">'+name+'</a></h3>'
            '<div>Style: '+style+'<br>'+status+'</div>')


class PartySanArchiveTests(unittest.TestCase):
    def test_index_to_roster_resume_and_cancellations(self):
        pages = {
            ROOT: '<a href="/en/history/2026">2026</a>'
                  '<a href="/en/history/1996-2004">old</a>'
                  '<a href="/en/history/2027">future</a>'
                  '<a href="https://evil.example/en/history/2025">foreign</a>',
            ROOT+"/2026": '<a href="/en/history/2026/bands-2026">Bands</a>'
                          '<a href="/en/history/2025/bands-2025">Wrong year</a>',
            ROOT+"/2026/bands-2026": (
                band("Known Example","added on: 26.09.2025")
                + band("Cancelled Example","has canceled")
                + band("Repeat","added on: 01.01.2026")
                + band("Repeat","has canceled")
                + band("Example plays Other","added on: 01.01.2026")
                + band("Second Example","added on: 04.08.2026")
                + '<h2>Footer</h2><h3>Unrelated</h3>'),
        }
        calls = []
        def fetch(url):
            calls.append(url)
            return pages[url]
        # The Party.San adapter excludes the current, not-yet-played year.
        state, _ = engine.cycle(CONFIG,HISTORY,engine.empty(),today=DAY,fetch=fetch,limit=1)
        self.assertNotIn(ROOT+"/2027",state["pages"])
        for offset in (1,2):
            day = DAY+dt.timedelta(days=offset)
            state, report = engine.cycle(CONFIG,HISTORY,state,today=day,fetch=fetch,limit=1)
            self.assertEqual(report["requestsAttempted"],1)
            _, again = engine.cycle(CONFIG,HISTORY,state,today=day,fetch=fetch,limit=1)
            self.assertEqual(again["requestsAttempted"],0)
        self.assertEqual(calls,[ROOT,ROOT+"/2026",ROOT+"/2026/bands-2026"])
        self.assertEqual(state["pages"][calls[-1]]["snapshots"][0]["names"],
                         ["Known Example","Second Example"])
        self.assertFalse(state["admissionAllowed"])
        self.assertFalse(state["publicationAllowed"])

    def test_flat_2025_path_and_wrong_year_or_unsafe_links(self):
        html = '<a href="/en/history/bands-2025">Bands</a>'
        self.assertEqual(engine.extract("party-san-history",ROOT+"/2025",html,DAY),
                         ([ROOT+"/bands-2025"],[]))
        for url in (ROOT+"/2025/bands-2026",ROOT+"/2025?extra=1",
                    "https://www.party-san.de.evil.example/en/history/2025"):
            self.assertIsNone(engine.edition_year("party-san-history",url))
        for html in ('<a href="/en/history/2026/bands-2026">Wrong</a>',
                     '<a href="https://evil.example/en/history/bands-2025">Wrong</a>'):
            with self.assertRaises(ValueError):
                engine.extract("party-san-history",ROOT+"/2025",html,DAY)
        with self.assertRaises(ValueError):
            engine.extract("party-san-history",ROOT+"/bands-2025",
                           band("Wrong date","added on: 04.08.2026"),DAY)

    def test_activated_for_private_discovery_only(self):
        self.assertEqual(prod.config_for_production(CONFIG)["festivals"][0]["adapter"],
                         "party-san-history")
        self.assertNotIn("summer-breeze-history", prod.ACTIVE_ADAPTERS)
        self.assertFalse(engine.empty()["admissionAllowed"])


if __name__ == "__main__":
    unittest.main()
