"""Regression for direct-root first-party artist profile review."""
from copy import deepcopy
from datetime import date
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "festival-automation"))

from grossesondes_cloud_sync import _verified_official_update_delta
from grossesondes_existing_official_updates import (
    individual_artist_profile_candidates, individual_artist_profile_proof,
    artist_profile_calendar_intervals, apply_independently_verified_updates,
)

DAY = "2026-12-13"
SITE = "https://www.fictionmetalfest.fr/"
PROGRAMME = SITE + "programmation/"
INFO = SITE + "infos-pratiques/"
ROW = {"slug": "fiction-metal-fest-2027", "name": "Fiction Metal Fest 2027",
       "officialSite": SITE, "status": "Annoncé", "startDate": "2027-07-30",
       "endDate": "2027-07-31", "lineup": [], "bands": 0, "price": None,
       "showOnMap": False, "lat": None, "lon": None,
       "lastVerified": "2026-12-13", "auditSources": [SITE]}
HOME = ('<main><h1>Fiction Metal Fest</h1>'
        '<a href="/programmation/">Programmation</a>'
        '<a href="/infos-pratiques/">Infos pratiques</a></main>')
GRID = ('<main><h1>Programmation</h1><ul>'
        '<li><a href="/iron-sound/">Iron Sound</a></li>'
        '<li><a href="/loud-river-2/">Loud River</a></li>'
        '<li><a href="/third-noise/">Third Noise</a></li>'
        '<li><a href="/fourth-echo/">Fourth Echo</a></li>'
        '</ul></main>')
PRACTICAL = ('<main><p>Fiction Metal Fest aura lieu du 29 au 31 juillet 2027 '
             'sur le site, avec une soirée warm-up le jeudi 29 juillet et '
             'deux jours de festival vendredi 30 et samedi 31 juillet !</p></main>')
MAIN = (date(2027, 7, 30), date(2027, 7, 31))
GLOBAL = (date(2027, 7, 29), date(2027, 7, 31))


def profile(name, range_text="Jeu. 29.07 > Sam. 31.07.2027"):
    return ('<main><h1>' + name + '</h1><h2>Metal</h2>'
            '<h2>Fiction Metal Fest #14</h2><h2>' + range_text +
            '</h2><h2>Venue</h2><h1>' + name + '</h1>'
            '<p>Biography mentions Other Band.</p></main>')


class LinkedIndividualArtistProofTests(unittest.TestCase):
    def test_only_visible_same_host_named_links_on_programme(self):
        found = individual_artist_profile_candidates(PROGRAMME, GRID, ROW)
        self.assertEqual(len(found), 4)
        self.assertIn((SITE + "loud-river-2/", "Loud River"), found)
        bad = ('<main><h1>Programmation</h1>'
               '<nav><a href="/iron-sound/">Iron Sound</a></nav>'
               '<a hidden href="/loud-river/">Loud River</a>'
               '<a href="https://other.example/third-noise/">Third Noise</a>'
               '<a href="/fourth-echo/">Wrong Name</a></main>')
        self.assertEqual(individual_artist_profile_candidates(PROGRAMME, bad, ROW), [])
        self.assertEqual(individual_artist_profile_candidates(SITE, GRID, ROW), [])

    def test_global_calendar_requires_fresh_split_proof(self):
        html = profile("Iron Sound")
        self.assertFalse(individual_artist_profile_proof(html, "Iron Sound", ROW, {MAIN}))
        allowed = artist_profile_calendar_intervals([(INFO, PRACTICAL)], ROW, DAY)
        self.assertEqual(allowed, {MAIN, GLOBAL})
        self.assertTrue(individual_artist_profile_proof(html, "Iron Sound", ROW, allowed))

    def test_reject_wrong_artist_edition_weekday_hidden_and_sensitive(self):
        for html in (
            profile("Other Band"),
            profile("Iron Sound").replace("Fiction Metal Fest", "Other Metal Fest"),
            profile("Iron Sound").replace("2027", "2026"),
            profile("Iron Sound").replace("Jeu.", "Ven."),
            profile("Iron Sound").replace("<h2>Fiction", "<h2 hidden>Fiction"),
            profile("Iron Sound").replace("Biography mentions Other Band.", "Annulé"),
            profile("Iron Sound").replace("#14", "14"),
        ):
            with self.subTest(html=html):
                self.assertFalse(individual_artist_profile_proof(
                    html, "Iron Sound", ROW, {MAIN, GLOBAL}))

    def test_conflicting_official_dates_reject_global_calendar(self):
        conflict = '<h1>Fiction Metal Fest 2027</h1><p>Fiction Metal Fest 2027 : 12 au 13 août 2027.</p>'
        self.assertEqual(artist_profile_calendar_intervals(
            [(INFO, PRACTICAL), (SITE, conflict)], ROW, DAY), set())

    def test_publisher_admits_fresh_profiles_with_bounded_fetch(self):
        before = {"schema": 1, "generatedAt": DAY, "festivals": [deepcopy(ROW)]}
        calls = []
        pages = {SITE: HOME, PROGRAMME: GRID, INFO: PRACTICAL,
                 SITE + "iron-sound/": profile("Iron Sound"),
                 SITE + "loud-river-2/": profile("Loud River"),
                 SITE + "third-noise/": profile("Third Noise"),
                 SITE + "fourth-echo/": profile("Fourth Echo")}
        def fetch(url):
            calls.append(url)
            return pages[url]
        after, report = apply_independently_verified_updates(
            before, before, DAY, fetch=fetch, limit=1, tick=1,
            commune_resolver=lambda *_: None)
        updated = after["festivals"][0]
        self.assertEqual(set(updated["lineup"]),
                         {"Iron Sound", "Loud River", "Third Noise", "Fourth Echo"})
        self.assertEqual(updated["bands"], 4)
        self.assertEqual(report["accepted"], [ROW["slug"]])
        self.assertTrue(_verified_official_update_delta(ROW, updated))
        self.assertIn(PROGRAMME, updated["auditSources"])
        self.assertIn(INFO, updated["auditSources"])
        self.assertTrue(all(u in updated["auditSources"] for u in pages))
        reviews = report["individual_artist_profile_review"]
        self.assertEqual(len(reviews), 1)
        self.assertEqual(reviews[0]["attempted"], 4)
        self.assertEqual(len(reviews[0]["proven"]), 4)
        self.assertTrue(reviews[0]["publication_authorized"])
        self.assertEqual(len(calls), 7)
        calls.clear()
        stable, report = apply_independently_verified_updates(
            after, after, DAY, fetch=fetch, limit=1, tick=2,
            commune_resolver=lambda *_: None)
        self.assertEqual(stable, after)
        self.assertEqual(report["accepted"], [])
        self.assertEqual(set(calls), {SITE, PROGRAMME, INFO})

    def test_partial_roster_is_extended_without_rereading_signed_artists(self):
        row = dict(ROW, lineup=["Iron Sound", "Loud River"], bands=2)
        before = {"schema": 1, "generatedAt": DAY, "festivals": [deepcopy(row)]}
        calls = []
        pages = {SITE: HOME, PROGRAMME: GRID, INFO: PRACTICAL,
                 SITE + "third-noise/": profile("Other Band"),
                 SITE + "fourth-echo/": profile("Fourth Echo")}
        def fetch(url):
            calls.append(url)
            return pages[url]
        after, report = apply_independently_verified_updates(
            before, before, DAY, fetch=fetch, limit=1, tick=1,
            commune_resolver=lambda *_: None)
        updated = after["festivals"][0]
        self.assertEqual(updated["lineup"], ["Iron Sound", "Loud River", "Fourth Echo"])
        self.assertTrue(_verified_official_update_delta(row, updated))
        self.assertEqual(set(calls), set(pages))
        review = report["individual_artist_profile_review"][0]
        self.assertEqual(review["already_signed"], 2)
        self.assertEqual(review["admitted"], ["Fourth Echo"])
        self.assertEqual({c["outcome"] for c in review["checks"]},
                         {"PROFILE_PROVEN", "PROFILE_UNPROVEN"})
        # The missing name can be admitted on a subsequent fresh recheck.
        pages[SITE + "third-noise/"] = profile("Third Noise")
        calls.clear()
        final, report = apply_independently_verified_updates(
            after, after, DAY, fetch=fetch, limit=1, tick=2,
            commune_resolver=lambda *_: None)
        self.assertEqual(final["festivals"][0]["lineup"],
                         ["Iron Sound", "Loud River", "Fourth Echo", "Third Noise"])
        self.assertTrue(_verified_official_update_delta(updated, final["festivals"][0]))
        self.assertNotIn(SITE + "fourth-echo/", calls)

    def test_audit_capacity_prevents_untraceable_admission(self):
        row = dict(ROW, auditSources=[SITE] + [SITE + "archive-" + str(i) for i in range(19)])
        before = {"schema": 1, "generatedAt": DAY, "festivals": [row]}
        pages = {SITE: HOME, PROGRAMME: GRID, INFO: PRACTICAL,
                 SITE + "iron-sound/": profile("Iron Sound"),
                 SITE + "loud-river-2/": profile("Loud River"),
                 SITE + "third-noise/": profile("Third Noise"),
                 SITE + "fourth-echo/": profile("Fourth Echo")}
        after, report = apply_independently_verified_updates(
            before, before, DAY, fetch=pages.__getitem__, limit=1, tick=1,
            commune_resolver=lambda *_: None)
        self.assertEqual(after, before)
        self.assertEqual(report["individual_artist_profile_review"][0]["admitted"], [])
        self.assertFalse(report["individual_artist_profile_review"][0]["publication_authorized"])


if __name__ == "__main__":
    unittest.main()
