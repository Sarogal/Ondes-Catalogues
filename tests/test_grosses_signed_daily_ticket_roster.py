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


class DirectPartialTicketTests(unittest.TestCase):
    def setUp(self):
        self.today = "2026-12-18"
        self.url = "https://www.helloasso.com/associations/fixture-prod/evenements/fixture-tribe-metal-fest-2"
        self.row = {"slug": "fixture-tribe-metal-fest-2-2027",
                    "name": "Fixture Tribe Metal Fest .2", "startDate": "2027-01-16",
                    "endDate": "2027-01-16", "lineup": ["Kanic","Hurricane","Gray Wolf D.C."],
                    "bands": 3, "organizer": "Association Fixture Prod", "city": "Example",
                    "venue": "Fixture Hall, Example", "status": "Confirmé",
                    "officialSite": self.url, "source": self.url, "auditSources": [self.url],
                    "lastVerified": "2026-10-22", "price": "20 € early bird ; 15 € adhérent/étudiant",
                    "notes": "Festival le 16 janvier. Trois groupes nommés et une tête d’affiche supplémentaire encore à annoncer ; ne pas présenter la programmation comme complète. | Lieu confirmé."}
        self.html = (
            "<main><h1>Fixture Tribe Metal Fest, soirée caritative</h1>"
            "<div>par Fixture Prod</div><div>On 16 janvier 2027, from 18h30</div>"
            "<p>KANIC, BURNING SKY, HURRICANE, GRAY WOLF + exposition ARTWORK</p>"
            "<p><strong>KANIC</strong></p><p>Groupe de metal.</p>"
            "<p><strong>BURNING SKY</strong></p><p>Groupe de deathcore.</p>"
            "<p><strong>HURRICANE</strong></p><p>Groupe de metal.</p>"
            "<p><strong>GRAY WOLF D.C</strong></p><p>Groupe de hardcore.</p>"
            "<div>EARLY BIRD PRÉVENTES</div><div>20€</div><div>Sold Out</div>"
            "<div>EARLY BIRD ADHÉRENT/ÉTUDIANT</div><div>15€</div><div>Sold Out</div>"
            "<div>BILLET - Starting at 24€</div><div>Concert caritatif.</div>"
            "<div>BILLET ADHÉRENT/ÉTUDIANT - Starting at 19€</div>"
            "<div>Sur justificatifs</div><div>VESTIAIRE - Starting at 1€</div>"
            "<div>FIXTURE HALL</div></main>")

    def test_partial_single_day_direct_ticket_updates_roster_and_available_prices(self):
        from grossesondes_signed_daily_ticket_roster import (
            direct_single_day_ticket_url, direct_single_day_ticket_update)
        self.assertEqual(direct_single_day_ticket_url(self.row,self.today),self.url)
        proof = direct_single_day_ticket_update(self.html,self.row,self.today,good_artist)
        self.assertEqual(proof["lineup"],self.row["lineup"]+["BURNING SKY"])
        self.assertEqual(proof["bands"],4)
        self.assertIn("dès 24 €",proof["price"])
        self.assertIn("dès 19 €",proof["price"])
        self.assertNotIn("1 €",proof["price"])
        self.assertIn("4 artistes nommément confirmés",proof["notes"])
        self.assertNotIn("encore à annoncer",proof["notes"])
        self.assertTrue(_verified_official_update_delta(self.row,{**self.row,**proof}))
        orig={"schema":1,"generatedAt":"2026-10-22","festivals":[self.row]}
        calls=[]
        result,report=apply_independently_verified_updates(
            orig,orig,self.today,fetch=lambda url:(calls.append(url) or self.html),tick=2)
        self.assertEqual(calls,[self.url])
        self.assertEqual(result["festivals"][0],{**self.row,**proof})
        self.assertEqual(report["accepted"],[self.row["slug"]])
        self.assertEqual(report["signed_direct_ticket_review"][0]["outcome"],
                         "DIRECT_TICKET_FIELDS_RECHECKED")
        self.assertEqual(report["rechecked_pages"],1)

    def test_direct_ticket_blocks_identity_disagreement_and_unsupported_source(self):
        from grossesondes_signed_daily_ticket_roster import (
            direct_single_day_ticket_url, direct_single_day_ticket_update)
        for html in (self.html.replace("16 janvier", "17 janvier"),
                     self.html.replace("par Fixture Prod", "par Other Prod"),
                     self.html.replace("Fixture Tribe Metal Fest, soirée", "Other Fest, soirée"),
                     self.html.replace("FIXTURE HALL", "OTHER HALL")):
            with self.subTest(html=html):
                self.assertEqual(direct_single_day_ticket_update(html,self.row,self.today,good_artist),{})
        for row in (dict(self.row,source="https://other.example/"),
                    dict(self.row,organizer="Other Prod"),
                    dict(self.row,auditSources=[]),dict(self.row,endDate="2027-01-17")):
            self.assertIsNone(direct_single_day_ticket_url(row,self.today))

    def test_unconfirmed_new_artist_and_sold_out_prices_do_not_leak_into_update(self):
        from grossesondes_signed_daily_ticket_roster import direct_single_day_ticket_update
        no_artist = self.html.replace("<p><strong>BURNING SKY</strong></p>","")
        proof=direct_single_day_ticket_update(no_artist,self.row,self.today,good_artist)
        self.assertNotIn("lineup",proof)
        sold=self.html.replace("BILLET - Starting at 24€</div>",
                               "BILLET - Starting at 24€</div><div>Sold Out</div>")
        proof=direct_single_day_ticket_update(sold,self.row,self.today,good_artist)
        self.assertNotIn("price",proof)
        self.assertEqual(proof["lineup"],self.row["lineup"]+["BURNING SKY"])
        bad_note={**self.row,**proof,"notes":"Arbitrary new note"}
        self.assertFalse(_verified_official_update_delta(self.row,bad_note))
