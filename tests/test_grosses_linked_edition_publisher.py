import sys
from pathlib import Path
import unittest
from copy import deepcopy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "festival-automation"))
from grossesondes_linked_edition_publisher import apply_linked_editions
from grossesondes_cloud_sync import safe_target

ROOT = "https://organizer.example.org/"
WINTER = ROOT + "events/winter/"
AUTUMN = ROOT + "events/autumn/"
DAY = "2026-12-16"
TITLE = "Northern Festival - vendredi 22 + samedi 23 octobre 2027"
PARENT = {"slug":"northern-festival-2026", "name":"Northern Festival 2026",
          "officialSite":ROOT, "startDate":"2026-10-23", "endDate":"2026-10-24"}
SIBLING = {"slug":"northern-festival-2027-winter", "name":"Northern Festival 2027 Winter Edition",
           "officialSite":WINTER, "startDate":"2027-02-19", "endDate":"2027-02-20",
           "lineup":["Winter Band"], "bands":1, "city":"Old Town", "lat":48.1, "lon":7.1}
HOME = ("<main><a href='"+WINTER+"'><h5>Northern Festival 2027 Winter Edition</h5>"
        "<p>19/02/2027 au 20/02/2027</p></a>"
        "<a href='"+AUTUMN+"'><h5>"+TITLE+"</h5>"
        "<p>22/10/2027 au 23/10/2027</p></a></main>")
DETAIL = ("<main><h1>"+TITLE+"</h1>"
          "<p>Vendredi 22 octobre 2027 au samedi 23 octobre 2027</p>"
          "<p>Concerts / Festivals — deux jours de punk rock.</p></main>")
LEAD = {"source_url":ROOT,"detail_url":AUTUMN,"title_hint":TITLE,
        "start_date_hint":"2027-10-22","end_date_hint":"2027-10-23",
        "review_only":True,"publication_authorized":False,"detail_verified":True,
        "qualification":"EXACT_LINKED_EDITION_DETAIL","verified_at":DAY}
PATCH = {"deferred":[{"slug":PARENT["slug"],"evidence_kind":"linked-edition-detail-review-only",
                     "safe_to_publish":False,"linked_edition_detail":LEAD}]}


class LinkedEditionPublisherTests(unittest.TestCase):
    def run_case(self, home=HOME, detail=DETAIL, patch=PATCH, rows=None, history=None):
        rows = [PARENT,SIBLING] if rows is None else rows
        signed = {"schema":1,"generatedAt":"2026-12-15","festivals":deepcopy(rows)}
        calls = []
        def fetch(url):
            calls.append(url)
            return {ROOT:home,AUTUMN:detail}[url]
        out, report = apply_linked_editions(
            signed,signed,{"knownFestivals":history or []},deepcopy(patch),DAY,fetch)
        return signed,out,report,calls

    def test_two_distinct_cards_and_detail_create_minimal_row(self):
        signed,out,report,calls = self.run_case()
        self.assertEqual(calls,[ROOT,AUTUMN])
        self.assertEqual(out["festivals"][:2],signed["festivals"])
        added = out["festivals"][-1]
        self.assertEqual(added["slug"],"northern-festival-2027-10-22")
        self.assertEqual(added["officialSite"],AUTUMN)
        self.assertEqual(added["lineup"],[])
        self.assertEqual(added["bands"],0)
        self.assertIsNone(added["city"])
        self.assertIsNone(added["lat"])
        self.assertFalse(added["showOnMap"])
        self.assertEqual(report["accepted"],[added["slug"]])
        # Exercise the actual production cardinality guard without altering it.
        filler = [{"slug": "fixture-" + str(i), "name": "Unrelated fixture"}
                  for i in range(98)]
        full_signed = dict(signed, festivals=signed["festivals"] + filler)
        full_out = dict(out, festivals=full_signed["festivals"] + [added])
        self.assertTrue(safe_target(full_signed,full_out,full_signed))

    def test_missing_sibling_card_may_be_reschedule_not_new_edition(self):
        _,out,report,calls = self.run_case(home=HOME[HOME.index("<a href='"+AUTUMN):])
        self.assertEqual(calls,[ROOT])
        self.assertEqual(len(out["festivals"]),2)
        self.assertEqual(report["accepted"],[])

    def test_private_url_is_not_a_fetch_destination(self):
        patch=deepcopy(PATCH)
        patch["deferred"][0]["linked_edition_detail"]["detail_url"]=ROOT+"unlinked/"
        _,_,report,calls=self.run_case(patch=patch)
        self.assertEqual(calls,[ROOT])
        self.assertEqual(report["accepted"],[])

    def test_wrong_detail_rejected(self):
        _,_,report,calls=self.run_case(detail=DETAIL.replace("22 octobre","29 octobre"))
        self.assertEqual(calls,[ROOT,AUTUMN])
        self.assertEqual(report["accepted"],[])

    def test_overlap_or_unknown_date_rejected_before_fetch(self):
        for row in (dict(SIBLING,startDate="2027-10-21",endDate="2027-10-23"),
                    dict(SIBLING,startDate=None,endDate=None)):
            _,_,report,calls=self.run_case(rows=[PARENT,row])
            self.assertEqual(calls,[])
            self.assertEqual(report["accepted"],[])

    def test_replay_does_not_duplicate_or_refetch(self):
        _,out,_,_=self.run_case()
        signed,after,report,calls=self.run_case(rows=out["festivals"])
        self.assertEqual(calls,[])
        self.assertEqual(after,signed)
        self.assertEqual(report["accepted"],[])

    def test_no_signed_parent_or_qualification_no_fetch(self):
        patch=deepcopy(PATCH)
        patch["deferred"][0]["linked_edition_detail"]["detail_verified"]=False
        for rows,p in (([PARENT,SIBLING],patch),([SIBLING],PATCH)):
            _,_,report,calls=self.run_case(rows=rows,patch=p)
            self.assertEqual(calls,[])
            self.assertEqual(report["accepted"],[])

    def test_history_overlap_blocks_new_row(self):
        _,_,report,calls=self.run_case(history=[dict(SIBLING,slug="archived-copy",
            startDate="2027-10-22",endDate="2027-10-23")])
        self.assertEqual(calls,[])
        self.assertEqual(report["accepted"],[])

    def test_build_candidate_signed_integration_and_replay(self):
        from test_grosses_stage import fixtures
        from grossesondes_cloud_sync import build_candidate
        cal, hist, patch = fixtures()
        cal["festivals"][0] = deepcopy(PARENT)
        cal["festivals"][3] = deepcopy(SIBLING)
        patch["deferred"] = deepcopy(PATCH["deferred"])
        snapshot = {"festivals.json":cal, "festival-history.json":hist}
        calls = []
        def fetch(url):
            calls.append(url)
            return {ROOT:HOME, AUTUMN:DETAIL}[url]
        out, report = build_candidate(
            snapshot, snapshot, patch, {}, DAY, trusted_published=True,
            linked_edition_fetcher=fetch)
        self.assertEqual(calls, [ROOT,AUTUMN])
        slug = "northern-festival-2027-10-22"
        self.assertEqual(report["linked_edition_publisher"]["accepted"], [slug])
        self.assertIn(slug, report["accepted_additions"])
        self.assertTrue(report["changed"])
        self.assertEqual(out["festivals"][:-1], cal["festivals"])
        replay, second = build_candidate(
            snapshot, {"festivals.json":out,"festival-history.json":hist},
            patch, {}, DAY, trusted_published=True,
            linked_edition_fetcher=lambda _: self.fail("Duplicate fetch"))
        self.assertEqual(replay, out)
        self.assertFalse(second["changed"])

    def test_untrusted_or_missing_signed_root_never_fetched(self):
        for row in (dict(PARENT, officialSite=None),
                    dict(PARENT, officialSite="http://organizer.example.org/")):
            _,_,report,calls=self.run_case(rows=[row,SIBLING])
            self.assertEqual(calls,[])
            self.assertEqual(report["accepted"],[])

    def test_discovery_only_is_nomination_and_independently_reproved(self):
        hint = {k:v for k,v in LEAD.items()
                if k not in ("detail_verified","qualification","verified_at")}
        patch = {"deferred":[{"slug":PARENT["slug"],
            "evidence_kind":"linked-edition-review-only","safe_to_publish":False,
            "observed_at":DAY,"linked_edition_lead":hint}]}
        _,out,report,calls=self.run_case(patch=patch)
        self.assertEqual(calls,[ROOT,AUTUMN])
        self.assertEqual(report["accepted"],["northern-festival-2027-10-22"])
        self.assertFalse(report["private_proposal_is_authority"])
        _,_,report,calls=self.run_case(patch=patch,detail="<h1>Other event</h1>")
        self.assertEqual(calls,[ROOT,AUTUMN])
        self.assertEqual(report["accepted"],[])

    def test_discovered_link_without_fresh_root_confirmation_is_not_fetched(self):
        hint = {k:v for k,v in LEAD.items()
                if k not in ("detail_verified","qualification","verified_at")}
        patch = {"deferred":[{"slug":PARENT["slug"],
            "evidence_kind":"linked-edition-review-only","safe_to_publish":False,
            "observed_at":DAY,"linked_edition_lead":hint}]}
        _,_,report,calls=self.run_case(patch=patch,home="<main>Old programme</main>")
        self.assertEqual(calls,[ROOT])
        self.assertEqual(report["accepted"],[])
