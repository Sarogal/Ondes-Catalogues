"""Current edition linked biographies: generic CMS route, no live requests."""
import sys
from pathlib import Path
import unittest
from copy import deepcopy
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"festival-automation"))

from grossesondes_existing_official_updates import (
    linked_year_labelled_biographies, page, apply_independently_verified_updates)
from grossesondes_cloud_sync import _verified_official_update_delta

SITE="https://organizer.example.org/"
LINK=SITE+"artistes-2026"
DAY="2026-12-16"
ROW={"slug":"northern-festival-2027","name":"Northern Festival 2027",
     "officialSite":SITE,"source":SITE,"auditSources":[SITE],
     "startDate":"2027-05-15","endDate":"2027-05-16","lineup":[],"bands":None,
     "city":"Montagny","lat":45.6,"lon":4.7,"showOnMap":True,
     "status":"Confirmé","lastVerified":"2026-12-15","price":None}
ROOT='<main><h1>Northern Festival 2027</h1><p>15 au 16 mai 2027</p></main><nav><a href="/artistes-2026">#Artistes 2027</a></nav>'
HTML=('<main><h2>ARTISTES 2027 :</h2><h3>La suite de la programmation très prochainement...</h3>'
      '<h2>Old Thunder (France) - Black Metal</h2>'
      '<p>Old Thunder joue au Northern Festival 2027 et cite un autre groupe.</p>'
      '<h2>New Storm (La Réunion / France) – Thrash Metal</h2>'
      '<p>Le groupe développe un univers musical puissant et incisif.</p>'
      '<h5>Nous suivre</h5></main>'
      '<footer><h2>Other Name (France) - Metal</h2><p>Autre texte.</p></footer>')
EXPECTED=["Old Thunder","New Storm"]


class LinkedBiographiesTests(unittest.TestCase):
    def read(self,html=HTML,root=ROOT,**kw):
        opts=dict(root=page(root),root_ok=True)
        opts.update(kw)
        return linked_year_labelled_biographies(LINK,html,ROW,DAY,**opts)

    def test_legacy_url_current_title_and_partial_roster(self):
        diagnostic={}
        self.assertEqual(self.read(diagnostic=diagnostic),EXPECTED)
        self.assertEqual(diagnostic["outcome"],"PROVEN_ADDITIVE_ROSTER")
        self.assertEqual(diagnostic["artist_labels"],2)

    def test_old_year_or_wrong_home_link_or_inactive_home_refused(self):
        self.assertEqual(self.read(root=ROOT.replace("#Artistes 2027","#Artistes 2026")),[])
        self.assertEqual(self.read(html=HTML.replace("ARTISTES 2027","ARTISTES 2026")),[])
        self.assertEqual(self.read(root_ok=False),[])
        self.assertEqual(self.read(root=ROOT.replace("/artistes-2026","/artistes-2025")),[])

    def test_biography_hidden_and_mixed_year_refused(self):
        self.assertEqual(self.read(html=HTML.replace("<h2>New Storm","<h2 hidden>New Storm")),[])
        self.assertEqual(self.read(html=HTML.replace("<p>Le groupe développe un univers musical puissant et incisif.</p>","")),[])
        self.assertEqual(self.read(html=HTML.replace("Nous suivre","ARTISTES 2026")),[])
        self.assertEqual(self.read(html=HTML.replace("Northern Festival 2027","Other Festival 2027")),[])
        self.assertEqual(self.read(html=HTML.replace("Thrash Metal","Cuisine")),[])

    def test_existing_publisher_reuses_link_and_accepts_additive_delta(self):
        before={"schema":1,"generatedAt":"2026-12-15","festivals":[deepcopy(ROW)]}
        calls=[]
        def fetch(url):
            calls.append(url)
            return {SITE:ROOT, LINK:HTML}[url]
        out,report=apply_independently_verified_updates(before,before,DAY,fetch=fetch,tick=1)
        updated=out["festivals"][0]
        self.assertEqual(updated["lineup"],EXPECTED)
        self.assertEqual(updated["bands"],2)
        self.assertEqual(calls,[SITE,LINK])
        self.assertIn(LINK,updated["auditSources"])
        self.assertTrue(_verified_official_update_delta(ROW,updated))
