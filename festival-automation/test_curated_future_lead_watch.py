"""Never publish inferred 2027 festivals; only fixed, visible primary claims."""
import copy
from datetime import date
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parent))
from curated_future_lead_watch import (
    load_leads, published_duplicate, select_leads, inspect_primary, scan,
    scan_if_catalogues_agree,
    SCHEMA, ALLOWED, DRAIG_ID, DRAIG_TICKET, DRAIG_HOME, MAX_LEADS,
    RAGE_ID, RAGE_TICKET, RAGE_INSTITUTION, checked_curated_fetch,
)

DAY = "2026-11-05"
DATA = json.loads(Path(__file__).with_name(
    "curated_future_leads.json").read_text(encoding="utf-8"))
LEADS = load_leads(DATA)
DRAIG = {"id": DRAIG_ID, "name": "DraigFest", "source_url": DRAIG_TICKET,
         "official_home_candidate": DRAIG_HOME, "date_phrase": "samedi 29 mai 2027",
         "start_date": "2027-05-29", "end_date": "2027-05-29",
         "city_hint": "La Roche-Maurice", "region_hint": "Bretagne", "genre_hint": "Metal / Punk / Rock"}
SAMPLE = LEADS[0]


def report(day=DAY):
    return {"schema": "grossesondes.source-watch-report.v1", "date": day}


def state():
    return {"schema": "grossesondes.source-watch.v1"}


def html(lead=SAMPLE, date_phrase=None):
    phrase = date_phrase if date_phrase is not None else lead["date_phrase"]
    return ("<main><h1>" + lead["name"] + "</h1>"
            "<p>Festival à venir en France. Édition confirmée sur "
            "notre site : " + phrase + ". Informations officielles "
            "sur le site de l'événement et les organisateurs.</p></main>")


class CuratedFutureLeadTests(unittest.TestCase):
    def test_configuration_fixed_primary_urls_only(self):
        self.assertIn(len(LEADS), (5, 6, MAX_LEADS))
        self.assertEqual(set(ALLOWED) - {DRAIG_ID, RAGE_ID},
                         {row["id"] for row in LEADS} - {DRAIG_ID, RAGE_ID})
        self.assertEqual(sum(x["start_date"] is None for x in LEADS), 1)
        self.assertEqual([x["id"] for x in LEADS if x["start_date"] is None], ["esqui-riot-2027"])
        for lead in LEADS:
            self.assertTrue(lead["source_url"].startswith("https://"))
            self.assertIn("2027", lead["date_phrase"])

    def test_unreviewed_host_query_and_path_never_fetched(self):
        for bad in ("http://www.mozhell.fr/fr/",
                    "https://127.0.0.1/internal",
                    "https://www.mozhell.fr/fr/?redirect=https://evil.fr",
                    "https://www.mozhell.fr/fr/another-2027",
                    "https://www.mozhell.fr.evil.fr/fr/"):
            copy_data = copy.deepcopy(DATA)
            copy_data["leads"][0]["source_url"] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                load_leads(copy_data)

    def test_dates_cannot_be_synthetic_or_partial(self):
        for start, end in (("2027-07-23", None),
                           ("2027-07-23", "2027-07-22"),
                           ("2028-07-23", "2028-07-24"),
                           ("2027-01-01", "2027-01-10")):
            data = copy.deepcopy(DATA)
            data["leads"][0]["start_date"] = start
            data["leads"][0]["end_date"] = end
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                load_leads(data)

    def test_hidden_date_or_name_does_not_support_a_primary_claim(self):
        hidden_date = ("<main><h1>MozHell Open Air</h1>"
                       "<p>Festival officiel 2027 en France.</p>"
                       "<script>" + SAMPLE["date_phrase"] + "</script></main>")
        self.assertEqual(inspect_primary(SAMPLE, hidden_date)[:2], (True, False))
        hidden_name = ("<main><h1>Festival inconnu</h1>"
                       "<p>Les dates sont " + SAMPLE["date_phrase"] +
                       " et la billetterie arrive bientôt.</p>"
                       "<div hidden>MozHell Open Air</div></main>")
        self.assertEqual(inspect_primary(SAMPLE, hidden_name)[:2], (False, True))

    def test_two_different_calendar_days_still_private(self):
        s, urls = state(), []
        def fetch(url):
            urls.append(url)
            return html()
        doc = {"festivals": []}
        first = scan(report(), s, [SAMPLE], doc, DAY, fetch, limit=1)
        self.assertEqual(first[0]["status"], "FIRST_PRIMARY_OBSERVATION_PRIVATE")
        self.assertFalse(first[0]["publication_authorized"])
        self.assertTrue(first[0]["dated_edition"])
        self.assertEqual(scan(report(), s, [SAMPLE], doc, DAY, fetch, limit=1), [])
        self.assertEqual(len(urls), 1)
        tomorrow = "2026-11-06"
        second = scan(report(tomorrow), s, [SAMPLE], doc,
                      tomorrow, fetch, limit=1)
        self.assertEqual(second[0]["status"], "TWO_DAYS_PRIMARY_OBSERVATION_PRIVATE")
        self.assertEqual(len(urls), 2)
        self.assertEqual(s["curated_future_lead_observations"][SAMPLE["id"]]
                         ["publication_authorized"], False)
        self.assertEqual(report().get("curated_future_leads_publications"), None)
        self.assertTrue(all(x["publication_authorized"] is False
                            for x in first + second))

    def test_dated_public_duplicate_is_not_added_as_another_lead(self):
        published = {"festivals": [{
            "slug": "other-slug", "name": "MozHell Open Air 2027",
            "startDate": "2027-07-23", "officialSite": "https://www.mozhell.fr/fr/",
        }]}
        self.assertTrue(published_duplicate(SAMPLE, published))
        calls = []
        outcome = scan(report(), state(), [SAMPLE], published, DAY,
                       lambda url: calls.append(url), limit=1)
        self.assertEqual(calls, [])
        self.assertEqual(outcome[0]["status"], "ALREADY_PUBLISHED")
        self.assertFalse(outcome[0]["publication_authorized"])

    def test_poisoned_state_never_becomes_a_fetch_destination(self):
        s = state()
        s["curated_future_lead_last_checked"] = {"https://127.0.0.1/": DAY}
        s["curated_future_lead_observations"] = {
            "https://127.0.0.1/": {"publication_authorized": True}}
        calls = []
        scan(report(), s, [SAMPLE], {"festivals": []}, DAY,
             lambda url: (calls.append(url) or html()), limit=1)
        self.assertEqual(calls, [SAMPLE["source_url"]])
        self.assertNotIn("https://127.0.0.1/", s["curated_future_lead_last_checked"])
        self.assertNotIn("https://127.0.0.1/", s["curated_future_lead_observations"])

    def test_source_unavailable_never_confirms_a_date(self):
        s = state()
        def down(_):
            raise OSError("503")
        result = scan(report(), s, [SAMPLE], {"festivals": []}, DAY, down, limit=1)
        self.assertEqual(result[0]["status"], "SOURCE_UNAVAILABLE")
        self.assertNotIn(SAMPLE["id"], s["curated_future_lead_observations"])

    def test_visible_change_retracts_prior_positive_observation(self):
        s = state()
        scan(report(), s, [SAMPLE], {"festivals": []}, DAY,
             lambda _: html(), limit=1)
        result = scan(report("2026-11-06"), s, [SAMPLE], {"festivals": []},
                      "2026-11-06", lambda _: html(date_phrase="juin 2028"),
                      limit=1)
        self.assertEqual(result[0]["status"], "VISIBLE_EVIDENCE_INSUFFICIENT")
        self.assertNotIn(SAMPLE["id"], s["curated_future_lead_observations"])

    def test_undated_festival_cannot_be_promoted_as_dated(self):
        lead = next(x for x in LEADS if x["id"] == "esqui-riot-2027")
        out = scan(report(), state(), [lead], {"festivals": []},
                   DAY, lambda _: html(lead), limit=1)
        self.assertEqual(out[0]["status"], "FIRST_PRIMARY_OBSERVATION_PRIVATE")
        self.assertFalse(out[0]["dated_edition"])
        self.assertFalse(out[0]["publication_authorized"])

    def test_budget_and_no_same_day_second_fetch(self):
        s, calls = state(), []
        scan(report(), s, LEADS, {"festivals": []}, DAY,
             lambda url: (calls.append(url) or html()), limit=2)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(set(calls)), 2)
        self.assertEqual(select_leads(LEADS, s["curated_future_lead_last_checked"],
                                      DAY, 2)[0]["id"],
                         sorted(x["id"] for x in LEADS if x["id"] not in
                                s["curated_future_lead_last_checked"])[0])
        with self.assertRaises(ValueError):
            scan(report(), s, LEADS, {"festivals": []}, DAY,
                 lambda url: html(), limit=3)

    def test_bad_report_and_unknown_config_rejected(self):
        s = state()
        with self.assertRaises(ValueError):
            scan(report("2026-11-06"), s, LEADS, {"festivals": []},
                 DAY, lambda _: html(), limit=1)
        data = copy.deepcopy(DATA)
        data["leads"][0]["id"] = "new-festival-unknown"
        with self.assertRaises(ValueError):
            load_leads(data)


    def test_failed_recheck_revokes_previous_primary_evidence(self):
        sample = SAMPLE
        s = state()
        live = {"festivals": []}
        first = scan(report(), s, [sample], live, DAY,
                     lambda _: html(), limit=1)
        self.assertEqual(first[0]["status"], "FIRST_PRIMARY_OBSERVATION_PRIVATE")
        self.assertIn(sample["id"], s["curated_future_lead_observations"])

        def unavailable(_):
            raise OSError("temporary failure")
        result = scan(report("2026-11-06"), s, [sample], live,
                      "2026-11-06", unavailable, limit=1)
        self.assertEqual(result[0]["status"], "SOURCE_UNAVAILABLE")
        self.assertNotIn(sample["id"], s["curated_future_lead_observations"])
        self.assertFalse(result[0]["publication_authorized"])

    def test_truncated_recheck_revokes_previous_primary_evidence(self):
        sample = SAMPLE
        s = state()
        live = {"festivals": []}
        scan(report(), s, [sample], live, DAY,
             lambda _: html(), limit=1)
        result = scan(report("2026-11-06"), s, [sample], live,
                      "2026-11-06", lambda _: "<html>oops</html>", limit=1)
        self.assertEqual(result[0]["status"], "SOURCE_UNAVAILABLE")
        self.assertNotIn(sample["id"], s["curated_future_lead_observations"])


    def test_pages_drift_skips_only_curated_research_without_mutating_proof(self):
        s = state()
        s["curated_future_lead_observations"] = {
            SAMPLE["id"]: {"status": "UNVERIFIED_PRIMARY_EDITION",
                           "firstSeen": DAY, "lastSeen": DAY}}
        before = copy.deepcopy(s)
        calls = []
        pages = {"schema": 1, "festivals": [], "generatedAt": DAY}
        git = {"schema": 1, "festivals": [], "generatedAt": "2026-11-06"}
        r = report()
        result = scan_if_catalogues_agree(
            r, s, [SAMPLE], pages, git, DAY,
            fetch=lambda url: calls.append(url), limit=1)
        self.assertEqual(result, [])
        self.assertEqual(calls, [])
        self.assertEqual(s, before)
        self.assertEqual(r["curated_future_leads_catalogue_status_review_only"],
                         "PUBLIC_CATALOGUE_DRIFT_SKIP")
        self.assertEqual(r["curated_future_leads_checked_review_only"], 0)
        self.assertEqual(r["curated_future_leads_publications"], 0)

    def test_unavailable_catalogue_is_not_false_negative_evidence(self):
        s = state()
        r = report()
        result = scan_if_catalogues_agree(
            r, s, [SAMPLE], None, {"schema": 1, "festivals": []},
            DAY, fetch=lambda url: self.fail("must not fetch organizer"))
        self.assertEqual(result, [])
        self.assertEqual(r["curated_future_leads_catalogue_status_review_only"],
                         "PUBLIC_CATALOGUE_UNAVAILABLE_OR_INVALID_SKIP")
        self.assertNotIn("curated_future_lead_last_checked", s)

    def test_matching_catalogues_keep_normal_two_day_scan(self):
        s = state()
        catalog = {"schema": 1, "festivals": []}
        first = report()
        result = scan_if_catalogues_agree(
            first, s, [SAMPLE], catalog, copy.deepcopy(catalog),
            DAY, fetch=lambda url: html(), limit=1)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["status"], "FIRST_PRIMARY_OBSERVATION_PRIVATE")
        self.assertEqual(first["curated_future_leads_catalogue_status_review_only"],
                         "MATCHED")
        second = report("2026-11-06")
        result = scan_if_catalogues_agree(
            second, s, [SAMPLE], catalog, copy.deepcopy(catalog),
            "2026-11-06", fetch=lambda url: html(), limit=1)
        self.assertEqual(result[0]["status"], "TWO_DAYS_PRIMARY_OBSERVATION_PRIVATE")
        self.assertEqual(second["curated_future_leads_publications"], 0)



if __name__ == "__main__":
    unittest.main()


    def test_draig_ticket_is_exact_review_only_and_one_day(self):
        data = copy.deepcopy(DATA)
        data["leads"] = [r for r in data["leads"] if r["id"] != DRAIG_ID] + [dict(DRAIG)]
        self.assertEqual(len(load_leads(data)), 6 + int(any(r['id'] == RAGE_ID for r in data['leads'])))
        page = ("<main><h1>DraigFest 2027</h1><p>Draig Production</p>"
                "<p>Du 29 au 30 mai 2027, de 16h à 02h.</p>"
                "<p>Quatrième édition. Samedi 29 mai 2027, terrain de Kermeur. 5 groupes.</p></main>")
        s = state()
        first = scan(report(), s, [DRAIG], {"festivals": []}, DAY,
                     lambda url: page, limit=1)
        self.assertEqual(first[0]["status"], "FIRST_PRIMARY_OBSERVATION_PRIVATE")
        self.assertFalse(first[0]["publication_authorized"])
        self.assertEqual(s["curated_future_lead_observations"][DRAIG_ID]["claim"][1:3],
                         ["2027-05-29", "2027-05-29"])

    def test_draig_wrong_ticket_path_or_two_day_guess_refused(self):
        for field, value in (("source_url", DRAIG_TICKET + "?redirect=x"),
                             ("source_url", DRAIG_TICKET.replace("2027", "2026")),
                             ("end_date", "2027-05-30"),
                             ("date_phrase", "30 mai 2027")):
            data = {"schema": SCHEMA, "leads": [dict(DRAIG, **{field:value})]}
            with self.subTest(field=field,value=value), self.assertRaises(ValueError):
                load_leads(data)

    def test_draig_name_spacing_duplicate_never_refetched(self):
        self.assertTrue(published_duplicate(DRAIG, {"festivals": [{
            "slug": "another-slug", "name": "Draig Fest 2027",
            "startDate": "2027-05-29"}]}))

class RagefestReviewedRouteTests(unittest.TestCase):
    def setUp(self):
        self.lead = dict(id=RAGE_ID, name="Ragefest", source_url=RAGE_TICKET,
                         official_home_candidate=RAGE_TICKET,
                         date_phrase="26 et 27 mars 2027",
                         start_date="2027-03-26", end_date="2027-03-27",
                         city_hint="Fontenay-le-Comte", region_hint="Pays de la Loire",
                         genre_hint="metal punk")
        self.page = ("<main><h1>Ragefest 2027</h1><p>Ex On n’a plus 20 ans. "
                     "Les 26 et 27 mars 2027 à Fontenay-le-Comte.</p></main>")

    def test_exact_route_and_old_location_refused(self):
        self.assertEqual(load_leads({"schema": SCHEMA, "leads": [self.lead]}), [self.lead])
        for bad in (dict(self.lead, city_hint="Chemillé-en-Anjou"),
                    dict(self.lead, source_url=RAGE_TICKET + "?redirect=x"),
                    dict(self.lead, end_date="2027-03-28")):
            with self.assertRaises(ValueError):
                load_leads({"schema": SCHEMA, "leads": [bad]})

    def test_alias_dedup_and_private_evidence(self):
        self.assertTrue(published_duplicate(self.lead, {"festivals": [
            {"name": "On n’a plus 20 ans 2027", "startDate": "2027-03-26"}]}))
        self.assertFalse(published_duplicate(self.lead, {"festivals": [
            {"name": "On n’a plus 20 ans 2026", "startDate": "2026-03-26"}]}))
        result = scan(report(), state(), [self.lead], {"festivals": []}, DAY,
                      fetch=lambda url: self.page, limit=1)
        self.assertEqual(result[0]["status"], "FIRST_PRIMARY_OBSERVATION_PRIVATE")
        self.assertFalse(result[0]["publication_authorized"])

    def test_corroboration_optional_and_never_approval(self):
        from curated_corroboration import configured_sources, scan as corroborate, build_report
        self.assertNotIn(RAGE_INSTITUTION, [x["url"] for x in configured_sources(
            [x for x in LEADS if x["id"] != RAGE_ID])])
        sources = configured_sources([self.lead])
        source = next(x for x in sources if x["lead"] == RAGE_ID)
        self.assertEqual(source["url"], RAGE_INSTITUTION)
        self.assertFalse(source["independence_verified"])
        s = state()
        scan(report(), s, [self.lead], {"festivals": []}, DAY, fetch=lambda _: self.page)
        corroborate(s, [self.lead], DAY, fetch=lambda _: self.page, sources=(source,))
        result = build_report([self.lead], s, {"festivals": []}, DAY, sources=(source,))
        self.assertEqual(result["independently_corroborated_count"], 0)

    def test_new_routes_hold_robots_and_never_follow_redirect(self):
        for url in (RAGE_TICKET, RAGE_INSTITUTION):
            with self.assertRaises(ValueError):
                checked_curated_fetch(url, robots_check=lambda _: {"allowed": False},
                                      page_fetch=lambda *a, **k: self.fail("no page read"))
            calls = []
            def fetch(target, **kw):
                calls.append((target, kw))
                return self.page
            self.assertEqual(checked_curated_fetch(
                url, robots_check=lambda _: {"allowed": True}, page_fetch=fetch), self.page)
            self.assertEqual(calls, [(url, {"max_redirects": 0})])

class VisibleDayBillTests(unittest.TestCase):
    def setUp(self):
        fixture = RagefestReviewedRouteTests()
        fixture.setUp()
        self.lead = fixture.lead
        self.html = (
            "<main><h1>Ragefest 2027</h1><h2>À propos</h2>"
            "<p>Le Ragefest (ex-On n’a plus 20 ans) reste à Fontenay-le-Comte "
            "les 26 et 27 mars 2027 pour deux jours de concerts. "
            "programmation VENDREDI : ULTRA VOMIT - CRISIX - RESOLVE - REVNOIR - SPLEEN "
            "programmation SAMEDI : TAGADA JONES - CACHEMIRE - CELKILT - LA P'TITE FUMÉE - STROLLAD</p>"
            "<h2>Line up</h2><ul><li>Tagada Jones</li><li>Ultra Vomit</li><li>Crisix</li>"
            "<li>Revnoir</li><li>La petite fumée</li><li>Celkilt</li></ul></main>")

    def test_description_retains_ten_not_six_without_approval(self):
        from curated_future_lead_watch import visible_day_bill
        from curated_future_review import build_dossiers
        hint = visible_day_bill(self.lead, self.html)
        self.assertEqual([len(d["artist_names"]) for d in hint["days"]], [5, 5])
        self.assertIn("LA P'TITE FUMÉE", hint["days"][1]["artist_names"])
        self.assertFalse(hint["publication_authorized"])
        s = state()
        scan(report(), s, [self.lead], {"festivals": []}, DAY,
             fetch=lambda _: self.html)
        dossier = build_dossiers([self.lead], s, {"festivals": []}, DAY)
        self.assertEqual(dossier["dossiers"][0]["day_bill_review_only"], hint)
        self.assertFalse(dossier["dossiers"][0]["lineup_verified"])
        self.assertIsNone(dossier["proposed_additions_review_only"][0]["candidate_fields"]["lineup"])
        self.assertFalse(dossier["safe_to_publish"])

    def test_hidden_wrong_days_wrong_city_and_unbounded_prose_rejected(self):
        from curated_future_lead_watch import visible_day_bill
        for bad in (
            self.html.replace("VENDREDI", "JEUDI"),
            self.html.replace("Fontenay-le-Comte", "Chemillé-en-Anjou"),
            self.html.replace("26 et 27 mars 2027", "26 et 27 mars 2026"),
            self.html.replace("programmation SAMEDI", "<span hidden>programmation SAMEDI</span>"),
            self.html.replace("<h2>Line up</h2>", "<h2>Suggestions</h2>"),
            self.html.replace("STROLLAD", "STROLLAD - Billetterie ouverte"),
            self.html.replace("deux jours de concerts", "festival annulé"),
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(visible_day_bill(self.lead, bad))

    def test_latest_read_replaces_hint_and_bad_private_state_is_ignored(self):
        from curated_future_review import build_dossiers
        s = state()
        scan(report(), s, [self.lead], {"festivals": []}, DAY, fetch=lambda _: self.html)
        record = s["curated_future_lead_observations"][RAGE_ID]
        record["day_bill_review_only"]["publication_authorized"] = True
        out = build_dossiers([self.lead], s, {"festivals": []}, DAY)
        self.assertIsNone(out["dossiers"][0]["day_bill_review_only"])
        tomorrow = "2026-11-06"
        scan(report(tomorrow), s, [self.lead], {"festivals": []}, tomorrow,
             fetch=lambda _: self.html.replace("<h2>Line up</h2>", "<h2>Suggestions</h2>"))
        out = build_dossiers([self.lead], s, {"festivals": []}, tomorrow)
        self.assertIsNone(out["dossiers"][0]["day_bill_review_only"])
