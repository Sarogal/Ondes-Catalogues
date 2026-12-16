import sys
from pathlib import Path
import unittest
from copy import deepcopy

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"festival-automation"))
from grossesondes_signed_daily_ticket_roster import (
    signed_daily_ticket_url, signed_daily_ticket_roster)
from grossesondes_existing_official_updates import (
    good_artist, apply_independently_verified_updates, partial_lineup_pending)
from grossesondes_cloud_sync import _verified_official_update_delta

SITE = "https://festival-exemple.fr/"
TICKET = "https://www.helloasso.com/associations/collectif-exemple/evenements/festival-exemple-7"
TODAY = "2026-12-16"
ROW = {"slug":"festival-exemple", "name":"Festival Exemple",
       "officialSite":SITE, "source":TICKET, "auditSources":[SITE,TICKET],
       "organizer":"Association Collectif Exemple", "city":"Rennes",
       "startDate":"2027-05-14","endDate":"2027-05-16",
       "lineup":["Old Thunder","Rancœur","Iron Wolf","Night Fire","Stone Band","Silver Moon"],
       "bands":6, "notes":"Programmation potentiellement partielle.",
       "lastVerified":"2026-10-14","status":"Confirmé","price":None,
       "lat":None,"lon":None,"showOnMap":False}
HOME = "<main><h1>Festival Exemple</h1><p>ÉDITION 2026</p><p>Rock et punk.</p></main>"
HTML = (
    "<main><h1>Festival Exemple #7</h1>"
    "<p>Festival Exemple revient à Rennes les 14, 15 et 16 mai 2027 pour une 7e édition.</p>"
    "<p><strong>VENDREDI 14 MAI</strong> Old Thunder, Rancoeur, Rebel Storm, Extra + Animation</p>"
    "<p><strong>SAMEDI 15 MAI</strong> Iron Wolf, Night Fire, 10 Juin, Extra + Stand</p>"
    "<p><strong>DIMANCHE 16 MAI</strong> Stone Band, Silver Moon, New Moon, Extra + Jeux</p>"
    "<p>Pass VENDREDI</p><p>VENDREDI 14 MAI : Old Thunder, Rancoeur, Rebel Storm, Extra + Animation</p>"
    "<p>Pass SAMEDI</p><p>SAMEDI 15 MAI : A VENIR, Iron Wolf, Night Fire, 10 Juin, Extra + Stand</p>"
    "<p>Pass DIMANCHE</p><p>DIMANCHE 16 MAI : Stone Band, Silver Moon, New Moon, Extra + Jeux</p>"
    "</main>")
EXPECTED = ["Old Thunder","Rancœur","Rebel Storm","Iron Wolf","Night Fire","10 Juin",
            "Stone Band","Silver Moon","New Moon"]


class SignedDailyTicketRosterTests(unittest.TestCase):
    def read(self,html=HTML,row=ROW):
        return signed_daily_ticket_roster(html,row,TODAY,good_artist)

    def test_signed_numbered_association_path_and_daily_roster(self):
        self.assertEqual(signed_daily_ticket_url(ROW),TICKET)
        self.assertEqual(self.read(),EXPECTED)
        self.assertTrue(partial_lineup_pending(ROW))

    def test_unregistered_source_wrong_association_or_event(self):
        for row in (dict(ROW,auditSources=[SITE]),
                    dict(ROW,organizer="Association Other"),
                    dict(ROW,name="Other Festival"),
                    dict(ROW,source=TICKET+"?other=1")):
            self.assertIsNone(signed_daily_ticket_url(row))
            self.assertEqual(self.read(row=row),[])

    def test_identity_city_year_number_and_dates(self):
        for text in (HTML.replace("Rennes","Nantes"), HTML.replace("7e édition","8e édition"),
                     HTML.replace("2027","2026"), HTML.replace("14, 15 et 16","15 et 16"),
                     HTML.replace("VENDREDI 14 MAI","JEUDI 14 MAI"),
                     HTML.replace("une 7e édition","une 7e édition annulée")):
            self.assertEqual(self.read(text),[])

    def test_missing_known_or_conflicting_duplicate_or_incomplete_days(self):
        for text in (HTML.replace("Old Thunder","Unknown Storm"),
                     HTML.replace("Rebel Storm","Other Storm",1),
                     HTML.replace("DIMANCHE 16 MAI","PROGRAMME DIMANCHE"),
                     HTML.replace("Rancoeur","<span hidden>Rancoeur</span>")):
            self.assertEqual(self.read(text),[])

    def test_never_infer_plus_tail_or_placeholder(self):
        got=self.read()
        self.assertNotIn("Extra",got)
        self.assertNotIn("Animation",got)
        self.assertNotIn("A VENIR",got)
        self.assertNotIn("Rancoeur",got)

    def test_integrated_existing_vendor_budget_and_safe_delta(self):
        original={"schema":1,"generatedAt":"2026-12-15","festivals":[deepcopy(ROW)]}
        calls=[]
        def fetch(url):
            calls.append(url)
            return {SITE:HOME,TICKET:HTML}[url]
        out,report=apply_independently_verified_updates(
            original,original,TODAY,fetch=fetch,tick=1)
        updated=out["festivals"][0]
        self.assertEqual(updated["lineup"],ROW["lineup"]+["Rebel Storm","10 Juin","New Moon"])
        self.assertEqual(updated["bands"],9)
        self.assertEqual(updated["price"],ROW["price"])
        self.assertEqual(updated["lat"],ROW["lat"])
        self.assertEqual(calls.count(TICKET),1)
        self.assertTrue(_verified_official_update_delta(ROW,updated))
        self.assertIn(ROW["slug"],report["accepted"])

    def test_diagnostic_distinguishes_proof_rejection_without_raw_content(self):
        for html, reason in (
                (HTML.replace("Rennes","Nantes"),"NO_DATED_EDITION_STATEMENT"),
                (HTML.replace("7e édition","8e édition"),"EDITION_NUMBER_UNPROVEN"),
                (HTML.replace("Rebel Storm","Other Storm",1),"CONFLICTING_REPEATED_DAY"),
                (HTML.replace("Old Thunder","Unknown Storm"),"SIGNED_ROSTER_NOT_CONTAINED")):
            diagnostic={}
            self.assertEqual(signed_daily_ticket_roster(
                html,ROW,TODAY,good_artist,diagnostic=diagnostic),[])
            self.assertEqual(diagnostic["outcome"],reason)
            self.assertNotIn("Other Storm",str(diagnostic))
        diagnostic={}
        self.assertEqual(signed_daily_ticket_roster(
            HTML,ROW,TODAY,good_artist,diagnostic=diagnostic),EXPECTED)
        self.assertEqual(diagnostic["outcome"],"PROVEN_ADDITIVE_ROSTER")
        self.assertEqual(diagnostic["unique_days"],3)

    def test_provider_header_span_and_repeated_tier_descriptions(self):
        # The provider's introductory text is not in a paragraph; it is
        # a span followed by generated programme and per-day ticket blocks.
        html=HTML.replace(
            '<p>Festival Exemple revient à Rennes les 14, 15 et 16 mai 2027 pour une 7e édition.</p>',
            '<div class="CampaignHeader--Description collapsed gradient">'
            '<span>Festival Exemple revient à Rennes les 14, 15 et 16 mai 2027 pour une 7e édition.</span>'
            '<div class="GeneratedContentWrapper">')
        html=html.replace("<p>Pass VENDREDI","</div></div><p>Pass VENDREDI",1)
        self.assertEqual(self.read(html),EXPECTED)

    def test_fetch_size_rejection_is_reported_without_extra_fetch(self):
        from dns_pinned_https import OfficialHTMLSizeError
        original={"schema":1,"generatedAt":"2026-12-15","festivals":[deepcopy(ROW)]}
        calls=[]
        def fetch(url):
            calls.append(url)
            if url == TICKET:
                raise OfficialHTMLSizeError("fixture")
            return HOME
        out,report=apply_independently_verified_updates(
            original,original,TODAY,fetch=fetch,tick=1)
        self.assertEqual(out,original)
        self.assertEqual(calls.count(TICKET),1)
        diagnostic=report["ticket_roster_review"][0]["diagnostic"]
        self.assertEqual(diagnostic["fetch"],"HTML_SIZE_LIMIT")
        self.assertFalse(report["ticket_roster_review"][0]["publication_authorized"])
