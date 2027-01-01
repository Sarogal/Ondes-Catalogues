"""Regression cases for individual dates on fixed-venue generalist programmes."""
import datetime as dt
import html
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import discover
import intake_archive
import source_admission_intake
import fixed_venue_dated_programme as programme
import triage

ROOT=Path(__file__).resolve().parent
SOURCES=json.loads((ROOT/"sources.json").read_text())
NATIONAL=json.loads((ROOT/"venues-national.json").read_text())
SOURCE=next(s for s in SOURCES["venues"] if s["id"]=="official-20261231-arenes-nimes-programme")
TODAY=dt.date(2026,12,31)
CASES=[
    ("slash","SLASH FEATURING MYLES KENNEDY & THE CONSPIRATORS","15 juin 2027"),
    ("fontaines-dc","FONTAINES D.C.","16 juin 2027"),
    ("queens-of-the-stone-age","QUEENS OF THE STONE AGE","23 juin 2027"),
    ("alice-cooper-beth-hart-jayler","ALICE COOPER - BETH HART - JAYLER","30 juin 2027"),
    ("zz-top-lynyrd-skynyrd","ZZ TOP - LYNYRD SKYNYRD","12 juillet 2027"),
    ("scorpions","SCORPIONS","15 juillet 2027"),
    ("placebo","PLACEBO","29 juin 2027"),
    ("ninho","NINHO","25 juin 2027"),
    ("christophe-mae-2","CHRISTOPHE MAE - COMPLET","01 juillet 2027"),
    ("bejart-ballet","BÉJART BALLET LAUSANNE","03 juillet 2027"),
]

def card(slug,title,date,prefix="/artiste/",href=None,attrs=""):
    url=href or prefix+slug+"/"
    return (f'<article {attrs}><figure><a href="{url}"><span>+</span></a></figure>'
            f'<header><h3><a href="{url}">{html.escape(title)}</a></h3></header>'
            f'<div><h4><span>{date}</span></h4></div></article>')

def read(body,source=SOURCE,final=None):
    return programme.index_candidates(body,final or source["url"],source,TODAY)

class ProgrammeTests(unittest.TestCase):
    def test_six_real_cases_plus_placebo_and_nonadmitted_music_are_review_only(self):
        rows=read("".join(card(*c) for c in CASES))
        self.assertEqual(len(rows),9) # ballet is not a concert
        by={r["sourceUrl"].split("/")[-2]:r for r in rows}
        for slug,_,_ in CASES[:7]:
            self.assertIn(slug,by)
        self.assertEqual(by["zz-top-lynyrd-skynyrd"]["artistNamesToVerify"],["ZZ TOP","LYNYRD SKYNYRD"])
        self.assertEqual(by["alice-cooper-beth-hart-jayler"]["artistNamesToVerify"],["ALICE COOPER","BETH HART","JAYLER"])
        self.assertEqual(by["slash"]["artistNamesToVerify"],["SLASH FEATURING MYLES KENNEDY & THE CONSPIRATORS"])
        self.assertEqual(by["zz-top-lynyrd-skynyrd"]["date"],"2027-07-12")
        self.assertTrue(by["christophe-mae-2"]["soldOutAsAnnounced"])
        for r in rows:
            self.assertFalse(r["publicationAllowed"])
            self.assertTrue(r["reviewRequired"])
            self.assertTrue(r["genreToConfirm"])
            self.assertTrue(r["lineupToConfirm"])
            self.assertFalse(r["officialDetailFound"])
            self.assertEqual(r["classification"],[])
            self.assertNotIn("latitude",r)
            self.assertEqual(triage.triage(r)["reviewBucket"],"genre_unknown")

    def test_same_profile_for_another_reviewed_source_no_hardcoded_artist_venue_or_year(self):
        other={**SOURCE,"id":"other","name":"Salle Exemple","city":"Lyon","department":"69",
               "url":"https://example.org/programme/","detailPathPrefix":"/soir/"
               }
        rows=read(card("new-band","New Band","2 février 2028",prefix="/soir/"),other)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["venue"],"Salle Exemple")
        self.assertEqual(rows[0]["sourceUrl"],"https://example.org/soir/new-band/")
        self.assertEqual(rows[0]["date"],"2028-02-02")

    def test_unscoped_dates_hidden_or_cross_domain_do_not_create_candidates(self):
        for body in [
            '<article><header><h3><a href="/artiste/x/">Group</a></h3></header></article><h4>15 juin 2027</h4>',
            card("x","Group","15 juin 2027",attrs="hidden"),
            card("x","Group","15 juin 2027",href="https://elsewhere.org/artiste/x/"),
            card("x","Group","15 juin 2027",href="/artiste/x/?tracking=yes"),
            card("x","Group","15 juin 2027",href="/artiste/x/#fragment"),
            card("x","Group","15 juin 2027",href="/other/x/"),
            card("x","Group","15 juin 2027",href="/artiste/../artiste/x/"),
            card("x","Group","15 juin"),card("x","Group","31 juin 2027"),
            card("x","Group ANNULE","15 juin 2027"),
            card("x","Group","15 juin 2026"),
        ]:
            self.assertEqual(read(body),[],body)

    def test_duplicate_detail_url_or_conflicting_dates_held(self):
        self.assertEqual(read(card("x","Group","15 juin 2027")+card("x","Group","16 juin 2027")),[])
        self.assertEqual(read(card("x","Group","15 juin 2027").replace("</article>","<h4>16 juin 2027</h4></article>")),[])

    def test_nonreviewed_source_held(self):
        self.assertEqual(read(card(*CASES[0]),{**SOURCE,"publish_automatically":True}),[])
        self.assertEqual(read(card(*CASES[0]),{**SOURCE,"priority":"P1"}),[])
        self.assertEqual(read(card(*CASES[0]),final="https://other.example.org/programme/"),[])

    def test_existing_rotation_and_origin_tracker_single_index_no_detail_fetch(self):
        body="".join(card(*c) for c in CASES[:7]);report=[]
        tracker=discover.adaptive_candidate_origins.Tracker()
        with patch.object(discover,"robots_allow",return_value=True), patch.object(discover,"download",return_value=(body,SOURCE["url"])) as fetch:
            candidates=discover.scan_venues({"venues":[SOURCE]},set(),TODAY,report,max_p2=1,origin_tracker=tracker)
        fetch.assert_called_once_with(SOURCE["url"])
        self.assertEqual(len(candidates),7)
        self.assertEqual(report[0]["sourceId"],SOURCE["id"])
        self.assertEqual(report[0]["eventDetailPagesFetched"],0)
        self.assertEqual(len(tracker._seen),7)

    def test_private_observation_restarts_when_only_support_changes(self):
        row=triage.triage(read(card(*CASES[2]))[0])
        def remember(previous, candidate, instant):
            return intake_archive.merge(previous, {
                "schema": intake_archive.DISCOVERY_SCHEMA,
                "candidates": [candidate], "triageCounts": {candidate["reviewBucket"]: 1},
            }, instant)[0]
        state=remember({},row,"2026-12-29T10:00:00+00:00")
        state=remember(state,row,"2026-12-30T10:00:00+00:00")
        self.assertEqual(state["items"][row["candidateId"]]["stableObservations"],2)
        changed={**row,"artistNamesToVerify":[row["leadArtist"],"ZEP"]}
        state=remember(state,changed,"2026-12-31T10:00:00+00:00")
        record=state["items"][row["candidateId"]]
        self.assertEqual(record["stableObservations"],1)
        self.assertEqual(record["status"],"pending_review")
        self.assertEqual(record["candidate"]["artistNamesToVerify"],[row["leadArtist"],"ZEP"])
        self.assertFalse(record["candidate"]["publicationAllowed"])
        queue=source_admission_intake.build(state,{"schemaVersion":1,"events":[]},TODAY,
                                           organizer_sources=[],reviewed_venues={})
        self.assertEqual(queue["previouslyUnreviewedHosts"],1)
        self.assertFalse(queue["automaticTrustGranted"])
        self.assertEqual(queue["reviewQueue"][0]["individualDetailClaimed"],0)
        self.assertEqual(queue["reviewQueue"][0]["examples"][0]["artistNamesToVerify"],
                         [row["leadArtist"],"ZEP"])
        self.assertTrue(queue["reviewQueue"][0]["examples"][0]["lineupToConfirm"])

    def test_source_registration_no_publisher_or_festival_authority(self):
        self.assertTrue(programme.source_matches(SOURCE))
        self.assertNotEqual(SOURCE["kind"],"official_venue_agenda_candidate")
        national=[v for v in NATIONAL["venues"] if v["id"]=="salle-arenes-nimes-30"]
        self.assertEqual(len(national),1)
        self.assertFalse(national[0]["enabled"])
        self.assertEqual(NATIONAL["counts"]["official"],sum(v["sourceType"]=="official" for v in NATIONAL["venues"]))

if __name__=="__main__":
    unittest.main()
