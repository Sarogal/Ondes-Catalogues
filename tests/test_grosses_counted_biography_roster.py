import sys
from pathlib import Path
import unittest
from copy import deepcopy
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"festival-automation"))
from grossesondes_counted_biography_roster import counted_biography_roster
from grossesondes_existing_official_updates import good_artist, apply_independently_verified_updates
from grossesondes_cloud_sync import _verified_official_update_delta

SITE="https://organizer.example.org/events/northern-2027/"
DAY="2026-12-16"
ROW={"slug":"northern-festival-2027-10-22","name":"Northern Festival 2027",
     "officialSite":SITE,"source":SITE,"auditSources":[SITE],
     "startDate":"2027-10-22","endDate":"2027-10-23","lineup":[],"bands":0,
     "city":None,"lat":None,"lon":None,"showOnMap":False,
     "status":"Annoncé","lastVerified":"2026-12-15","price":None}
HTML=("<main><h1>Northern Festival - vendredi 22 + samedi 23 octobre 2027</h1>"
      "<p>Vendredi 22 octobre 2027 au samedi 23 octobre 2027</p>"
      "<p>Northern Festival revient en octobre 2027. Les 4 premiers noms de l’affiche donnent le ton.</p>"
      "<h3>Vendredi 22 octobre 2027</h3>"
      "<p><strong>Old Thunder (punk rock)</strong><br/>Une biographie cite un autre groupe.</p>"
      "<p>New Storm (crossover)<br/>Biographie.</p>"
      "<h3>Samedi 23 octobre 2027</h3>"
      "<p>Iron Wolf (métal)<br/>Biographie.</p>"
      "<p>New Moon (ska punk)<br/>Biographie.</p>"
      "<h3>Infos pratiques</h3><p>Other Name (rock)<br/>Not in programme.</p></main>")
EXPECTED=["Old Thunder","New Storm","Iron Wolf","New Moon"]

class CountedBiographyRosterTests(unittest.TestCase):
    def read(self,html=HTML,row=ROW):
        return counted_biography_roster(html,row,DAY,good_artist)
    def test_exact_count_and_days_without_existing_roster(self):
        self.assertEqual(self.read(),EXPECTED)
    def test_cms_empty_outer_paragraph_and_inline_artist_genre(self):
        # Reproduce the raw CMS shape, not the cleaned semantic extraction.
        html = HTML.replace("<p>Northern Festival", "<p>  <p>Northern Festival", 1)
        html = html.replace("</main>", "</p></main>")
        html = html.replace("<strong>Old Thunder (punk rock)</strong>",
                            "<strong>Old Thunder</strong> <em>(punk rock)</em>")
        self.assertEqual(self.read(html), EXPECTED)
        self.assertEqual(self.read(html.replace("<p>  <p>", "<p>Other text<p>", 1)), [])
        self.assertEqual(self.read(HTML.replace("<br/>", "<br hidden/>", 1)), [])
    def test_no_biography_or_outside_programme_names(self):
        self.assertNotIn("Other Name",self.read())
        self.assertEqual(self.read(HTML.replace("<br/>Biographie."," Biographie.",1)),[])
    def test_count_date_and_genre_mismatch(self):
        for bad in (HTML.replace("4 premiers","5 premiers"),
                    HTML.replace("Samedi 23 octobre 2027</h3>","Dimanche 23 octobre 2027</h3>"),
                    HTML.replace("New Storm (crossover)","New Storm (cuisine)"),
                    HTML.replace("Northern Festival -","Other Festival -"),
                    HTML+"<p>19/02/2027 au 20/02/2027</p>"):
            self.assertEqual(self.read(bad),[])
    def test_hidden_artist_and_conflicting_signed_roster(self):
        self.assertEqual(self.read(HTML.replace("<p>New Storm","<p hidden>New Storm")),[])
        self.assertEqual(self.read(row=dict(ROW,lineup=["Missing"],bands=1)),[])
        self.assertEqual(self.read(row=dict(ROW,lineup=["Old Thunder"],bands=1)),EXPECTED)
    def test_integrated_no_extra_request_and_delta(self):
        original={"schema":1,"generatedAt":"2026-12-15","festivals":[deepcopy(ROW)]}
        calls=[]
        def fetch(url):
            calls.append(url)
            self.assertEqual(url,SITE)
            return HTML
        out,report=apply_independently_verified_updates(original,original,DAY,fetch=fetch,tick=1)
        updated=out["festivals"][0]
        self.assertEqual(updated["lineup"],EXPECTED)
        self.assertEqual(updated["bands"],4)
        self.assertEqual(calls,[SITE])
        self.assertTrue(_verified_official_update_delta(ROW,updated))
        self.assertIn(ROW["slug"],report["accepted"])
