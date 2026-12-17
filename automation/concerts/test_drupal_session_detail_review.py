"""Synthetic fixtures reproduce the observed Bal Chavaux session markup."""
import datetime as dt
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import drupal_session_detail_review as p
import discover

TODAY = dt.date(2026,12,17)
URL = p.AGENDA+"/example-alpha-beta"
SOURCE = {"id":p.SOURCE_ID, "url":p.AGENDA, "name":"Bal Chavaux",
          "city":"Montreuil","department":"93","priority":"P2",
          "publish_automatically":False}
SESSION = ('<div class="lb_session-accordion-item"><span class="lb_session-date" '
           'data-day="09" data-day-name="Mardi" data-day-name-short="Mar." '
           'data-month="Février" data-month-short="Févr." data-year="2027">'
           '<span class="lb_session-start-date-day-name">Mar.</span>'
           '<span class="lb_session-start-date-day">09</span>'
           '<span class="lb_session-start-date-month">Févr.</span>'
           '<span class="lb_session-start-date-year">2027</span></span>'
           '<span class="lb_session-hour">19:00 à 22:30</span></div>')
HTML = ('<main><article class="node--type-evenement node--view-mode-full">'
        '<h1>Alpha Band + Beta Band</h1>'
        '<span class="evt-location-location">Bal Chavaux</span>'+SESSION+
        '<div class="field--name-field-editorial"><p><strong>Alpha Band</strong><br/>Biography.</p>'
        '<p><strong>Beta Band</strong> (Death Metal / Hardcore, France)</p></div>'
        '</article></main>')


class DrupalSessionReviewTests(unittest.TestCase):
    def test_explicit_single_session_and_artist_local_genre(self):
        r=p.candidate(HTML,URL,SOURCE,TODAY)
        self.assertEqual(r["date"],"2027-02-09")
        self.assertEqual(r["leadArtist"],"Alpha Band + Beta Band")
        self.assertEqual(r["city"],"Montreuil")
        self.assertEqual(r["department"],"93")
        self.assertEqual(r["classification"],["Death Metal","Hardcore"])
        self.assertIsNone(r["localTime"])
        self.assertTrue(r["venueAddressToVerify"])
        self.assertTrue(r["coordinatesToVerify"])
        self.assertFalse(r["publicationAllowed"])

    def test_date_contradictions_missing_year_and_multiple_sessions_held(self):
        for html in (HTML.replace('data-day="09"','data-day="10"'),
                     HTML.replace('data-day-name="Mardi"','data-day-name="Mercredi"'),
                     HTML.replace('>2027</span>','>2026</span>'),
                     HTML.replace('data-year="2027"',''),
                     HTML.replace(SESSION,SESSION+SESSION)):
            self.assertIsNone(p.candidate(html,URL,SOURCE,TODAY))
        self.assertIsNone(p.candidate(HTML,URL,SOURCE,dt.date(2027,2,10)))

    def test_title_location_and_cancellation_guards(self):
        for html in (HTML.replace("Alpha Band + Beta Band","Example Show"),
                     HTML.replace("Alpha Band + Beta Band","Alpha Band + TBA"),
                     HTML.replace(">Bal Chavaux</span>",">Other Venue</span>"),
                     HTML.replace("Biography.","Concert annulé.")):
            self.assertIsNone(p.candidate(html,URL,SOURCE,TODAY))

    def test_unrelated_genre_and_unconfirmed_bill_held(self):
        for html in (HTML.replace("(Death Metal / Hardcore, France)","(Hardcore Techno, France)"),
                     HTML.replace("<strong>Beta Band</strong>","<strong>Other Band</strong>"),
                     HTML.replace("(Death Metal / Hardcore, France)","Inspired by death metal bands"),
                     HTML.replace("<p><strong>Beta Band","<p hidden><strong>Beta Band")):
            self.assertIsNone(p.candidate(html,URL,SOURCE,TODAY))

    def test_exact_source_and_path_required(self):
        for url in (p.AGENDA,URL+"?token=x",URL.replace("balchavaux.fr","evil.example"),
                    URL.replace("/agenda/","/blog/")):
            self.assertIsNone(p.candidate(HTML,url,SOURCE,TODAY))
        self.assertIsNone(p.candidate(HTML,URL,dict(SOURCE,city="Paris"),TODAY))

    def test_existing_rotation_reuses_fetched_page_without_extra_reads(self):
        listing=('<a href="/agenda">Agenda</a><a href="/agenda?filter=concert">Filter</a>'
                 '<a href="/agenda/example-alpha-beta">Alpha Band + Beta Band</a>')
        calls=[]
        def fetch(url,*args,**kwargs):
            calls.append(url)
            return (listing if url==p.AGENDA else HTML),url
        report=[]
        with patch.object(discover,"download",side_effect=fetch), \
                patch.object(discover,"robots_allow",return_value=True):
            rows=discover.scan_venues({"venues":[SOURCE]},set(),TODAY,report)
        self.assertEqual(calls,[p.AGENDA,URL])
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["source"],p.SOURCE_LABEL)
        self.assertEqual(report[0]["htmlVisibleBillLeads"],1)
        self.assertFalse(rows[0]["publicationAllowed"])
