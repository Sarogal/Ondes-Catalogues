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

    def test_diagnostic_reports_rejection_stage_without_html_or_names(self):
        for html, reason in (
                (HTML.replace("4 premiers", "5 premiers"), "ARTIST_COUNT_MISMATCH"),
                (HTML.replace("4 premiers noms de l’affiche", "des noms"), "ANNOUNCED_COUNT_UNPROVEN"),
                (HTML.replace("Northern Festival -","Other Festival -"), "TITLE_IDENTITY_UNPROVEN"),
                (HTML.replace("Samedi 23 octobre 2027</h3>", "Programmation</h3>"), "INCOMPLETE_DAY_COVERAGE"),
                (HTML.replace("<p>Northern Festival", "<p>Other text<p>Northern Festival", 1),
                 "VISIBLE_BLOCK_PARSE_REJECTED")):
            diagnostic={}
            self.assertEqual(counted_biography_roster(
                html,ROW,DAY,good_artist,diagnostic=diagnostic),[])
            self.assertEqual(diagnostic["outcome"],reason)
            self.assertNotIn("Old Thunder",str(diagnostic))
        diagnostic={}
        self.assertEqual(counted_biography_roster(
            HTML,ROW,DAY,good_artist,diagnostic=diagnostic),EXPECTED)
        self.assertEqual(diagnostic["outcome"],"PROVEN_ROSTER")
        self.assertEqual(diagnostic["artist_labels"],4)
        self.assertEqual(diagnostic["matched_days"],2)

    def test_structural_rejection_reports_only_tags_and_position(self):
        diagnostic = {}
        html = HTML.replace("<p>Northern Festival", "<p>Private text<p>Northern Festival", 1)
        self.assertEqual(counted_biography_roster(
            html, ROW, DAY, good_artist, diagnostic=diagnostic), [])
        self.assertEqual(diagnostic["outcome"], "VISIBLE_BLOCK_PARSE_REJECTED")
        detail = diagnostic["structural_rejection"]
        self.assertEqual(detail["previous_tag"], "p")
        self.assertEqual(detail["incoming_tag"], "p")
        self.assertTrue(detail["previous_nonempty"])
        self.assertGreaterEqual(detail["completed_blocks"], 2)
        self.assertGreaterEqual(detail["line"], 1)
        self.assertGreaterEqual(detail["column"], 0)
        self.assertNotIn("Private text", str(diagnostic))
        self.assertEqual(counted_biography_roster(
            HTML, ROW, DAY, good_artist, diagnostic=diagnostic), EXPECTED)
        self.assertNotIn("structural_rejection", diagnostic)

    def test_direct_heading_implicitly_closes_nonempty_paragraph(self):
        html = HTML.replace("donnent le ton.</p>", "donnent le ton.", 1)
        html = html.replace("Biographie.</p><h3>Samedi",
                            "Biographie.<h3>Samedi", 1)
        diagnostic = {}
        self.assertEqual(counted_biography_roster(
            html, ROW, DAY, good_artist, diagnostic=diagnostic), EXPECTED)
        self.assertEqual(diagnostic["outcome"], "PROVEN_ROSTER")
        self.assertEqual(diagnostic["matched_days"], 2)
        self.assertEqual(self.read(html.replace("4 premiers", "5 premiers")), [])
        self.assertEqual(self.read(html.replace("Samedi 23 octobre 2027</h3>",
                                               "Infos pratiques</h3>")), [])
        self.assertEqual(self.read(html.replace("Biographie.<h3>Samedi",
                                               "Biographie.<strong><h3>Samedi")), [])
        self.assertEqual(self.read(html.replace("<h3>Samedi", "<h3 hidden>Samedi")), [])

    def test_implicit_paragraph_heading_integrated_delta(self):
        html = HTML.replace("donnent le ton.</p>", "donnent le ton.", 1)
        original = {"schema": 1, "generatedAt": "2026-12-15",
                    "festivals": [deepcopy(ROW)]}
        calls = []
        def fetch(url):
            calls.append(url)
            self.assertEqual(url, SITE)
            return html
        out, report = apply_independently_verified_updates(
            original, original, DAY, fetch=fetch, tick=1)
        updated = out["festivals"][0]
        self.assertEqual(updated["lineup"], EXPECTED)
        self.assertEqual(updated["bands"], 4)
        self.assertEqual(calls, [SITE])
        self.assertTrue(_verified_official_update_delta(ROW, updated))
        self.assertIn(ROW["slug"], report["accepted"])

    def test_visible_ancestor_end_closes_paragraph_without_leaking_next_block(self):
        html = HTML.replace("<p>Northern Festival", "<div><p>Northern Festival", 1)
        html = html.replace("donnent le ton.</p>", "donnent le ton.</div>", 1)
        html = html.replace("<p>New Storm", "<div><p>New Storm", 1)
        html = html.replace("Biographie.</p><h3>Samedi",
                            "Biographie.</div><h3>Samedi", 1)
        self.assertEqual(self.read(html), EXPECTED)
        self.assertEqual(self.read(html.replace("4 premiers", "5 premiers")), [])
        self.assertEqual(self.read(html.replace("Samedi 23 octobre 2027</h3>",
                                               "Infos pratiques</h3>")), [])
        self.assertEqual(self.read(html.replace("Biographie.</div><h3>Samedi",
                                               "Biographie.<span hidden></div><h3>Samedi")), [])

    def test_nested_hidden_paragraph_does_not_close_visible_parent(self):
        html = HTML.replace("New Storm (crossover)<br/>",
                            "New Storm (crossover)<p hidden>Hidden words</p><br/>")
        self.assertEqual(self.read(html), EXPECTED)
