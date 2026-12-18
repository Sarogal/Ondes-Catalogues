from datetime import date
import unittest

from grossesondes_structured_edition import (
    ARCHIVED_ALTERNATE_SOURCES, alternate_archived_parent,
    reviewed_ticket_dates, validate_archived_structured_edition,
)
from grossesondes_archived_html_intake import candidate, generic_rotating_sources
from grossesondes_cloud_sync import collect_registered_edition_sources

TODAY = date(2026,12,18)


def parent(slug):
    route = ARCHIVED_ALTERNATE_SOURCES[(slug,2027)]
    return dict(slug=slug, name=route["archiveName"], officialSite=route["archiveSite"],
                organizer=route["archiveOrganizer"], source=route.get("archiveSource"),
                startDate="2026-04-04", endDate="2026-04-05", lastKnownYear=2026)


def spec(slug):
    route = ARCHIVED_ALTERNATE_SOURCES[(slug,2027)]
    return dict(officialSite=route["url"], proofUrl=route["url"], year=2027,
                alternateOfficialRoute=True)


LANGUE = """
<h1>Languederock 4</h1><p>Par Rock Enchant</p>
<p>Du ven 27 août 2027 à 15:00</p><p>Au dim 29 août 2027 à 01:00</p>
<p>LANGUEDEROCK #4 — Les 27 et 28 août 2027, on remet ça !</p>
<p>Un festival associatif porté par Rock Enchant.</p>"""
BAL = """
<h1>Le Bal des Vauriens 7</h1>
<p>From Friday April 30, 2027 at 5:00 PM to Saturday May 1, 2027 at 11:59 PM</p>
<h2>About the event</h2><p>BSC et Los Locos présente : LE BAL DES VAURIENS 7</p>
<p>Vendredi 30 Avril : Groupe A. Samedi 1er Mai : Groupe B.</p>"""


class ReviewedOrganizerTicketRoutes(unittest.TestCase):
    def test_exact_route_admission_and_no_inherited_fields(self):
        for slug,html,days in [
            ("languederock",LANGUE,("2027-08-27","2027-08-28")),
            ("le-bal-des-vauriens",BAL,("2027-04-30","2027-05-01")),
        ]:
            with self.subTest(slug=slug):
                old=parent(slug)
                proposal=candidate(old,spec(slug),html,TODAY)
                self.assertIsNotNone(proposal)
                self.assertEqual((proposal["startDate"],proposal["endDate"]),days)
                self.assertEqual(proposal["lineup"],[])
                self.assertIsNone(proposal["venue"])
                self.assertFalse(proposal["showOnMap"])
                verified=validate_archived_structured_edition(proposal,old,html,TODAY.isoformat(),proposal["proofMode"])
                self.assertIsNotNone(verified)
                self.assertIn("billetterie officielle",verified["verificationStatus"])
                self.assertEqual(old["officialSite"],ARCHIVED_ALTERNATE_SOURCES[(slug,2027)]["archiveSite"])

    def test_refuses_missing_organizer_cancelled_or_ambiguous_window(self):
        slug="languederock"
        old=parent(slug)
        for html in [
            LANGUE.replace("Rock Enchant","Other Organizer"),
            LANGUE.replace("Languederock 4","Languederock 5"),
            LANGUE.replace("on remet ça","annulé"),
            LANGUE.replace("Les 27 et 28 août 2027","Notre festival"),
            LANGUE.replace("à 01:00","à 15:00"),
            LANGUE + "<p>10 septembre 2027</p>",
            LANGUE + '<script type="application/ld+json">{"@type":"MusicFestival","name":"Languederock 4","startDate":"2027-08-27","endDate":"2027-09-29","eventStatus":"EventScheduled"}</script>',
        ]:
            with self.subTest(html=html):
                self.assertIsNone(candidate(old,spec(slug),html,TODAY))
        self.assertIsNone(alternate_archived_parent(dict(old,organizer="Other"),2027))
        self.assertIsNone(candidate(old,dict(spec(slug),proofUrl="https://evil.example/"),LANGUE,TODAY))

    def test_french_full_range_and_null_site_publisher_fetch(self):
        slug="le-bal-des-vauriens"
        old=parent(slug)
        html=BAL.replace("From Friday April 30, 2027 at 5:00 PM to Saturday May 1, 2027 at 11:59 PM",
                         "Du 30 avril au 01 mai 2027, à partir de 17h")
        proposal=candidate(old,spec(slug),html,TODAY)
        self.assertIsNotNone(proposal)
        forged=dict(proposal, source="https://evil.example/")
        called=[]
        def fetch(url):
            called.append(url)
            return html
        result=collect_registered_edition_sources({"additions":[proposal,forged]}, {}, archived={slug:old}, alternate_fetcher=fetch)
        self.assertEqual(called,[spec(slug)["proofUrl"]])
        self.assertEqual(result["registered-edition:"+proposal["slug"]],html)
        self.assertIsNone(validate_archived_structured_edition(forged,old,html,TODAY.isoformat(),proposal["proofMode"]))
        self.assertIsNone(alternate_archived_parent(dict(old,source="https://unknown.example/"),2027))
        selected=generic_rotating_sources({slug:old},set(),set(),{},TODAY)
        self.assertEqual(selected[slug],spec(slug))

if __name__=="__main__":
    unittest.main()
