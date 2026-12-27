"""Offline security and productivity checks for the archive-homepage pilot."""
from copy import deepcopy
import unittest

from historical_future_lead_watch import (
    APPROVED, HISTORY_GIT, HISTORY_PAGES, STATUS,
    choose_roster, load_verified_roster, scan, validated_hints,
    validated_roster, visible_future_years, visible_future_date_hints,
)
from national_discovery_queue import build_queue

TODAY = "2026-11-09"
TOMORROW = "2026-11-10"


def historical():
    return {
        "schema": 2,
        "knownFestivals": [
            {"slug": slug, "name": name, "region": region,
             "officialSite": url, "startDate": "2026-06-01",
             "endDate": "2026-06-02", "lastKnownYear": 2026}
            for slug, (name, region, url) in APPROVED.items()
        ],
    }


def state():
    return {"schema": "grossesondes.source-watch.v1",
            "regional_festival_candidates_review_only": {},
            "institutional_agenda_candidate_pages": {},
            "secondary_source_candidates_private": {}}


def report(day=TODAY, archive="CONSISTENT"):
    return {"schema": "grossesondes.source-watch-report.v1",
            "date": day, "source_reference_leads_review_only": [],
            "historical_future_watch_archive_status_private": archive}


class HistoricalHomepageTests(unittest.TestCase):
    def test_twentyfive_approved_historical_roots_valid_and_spread_across_regions(self):
        roster = validated_roster(historical(), TODAY)
        self.assertEqual(len(roster), 25)
        self.assertEqual(len({x["region"] for x in roster.values()}), 12)
        self.assertTrue(all(x["url"].startswith("https://") for x in roster.values()))

    def test_hs_fest_future_edition_is_research_only(self):
        roster = validated_roster(historical(), TODAY)
        hs = roster["hs-fest"]
        self.assertEqual(hs["url"], "https://hsfest.fr/")
        self.assertEqual(hs["region"], "Auvergne-Rhône-Alpes")
        s = state()
        checks = scan(s, {"hs-fest": hs}, TODAY, fetch=lambda url:
                      "<main><h1>HS Fest 2027</h1><p>Prochaine édition à venir.</p></main>")
        self.assertEqual(checks[0]["status"], "YEAR_MENTION_REVIEW_ONLY")
        queue = build_queue(s, report(), [], TODAY)
        self.assertEqual(queue["publications"], 0)
        self.assertFalse(queue["dossiers"][0]["publication_authorized"])

    def test_hs_fest_social_url_cannot_authorize_fetch(self):
        doc = historical()
        row = next(r for r in doc["knownFestivals"] if r["slug"] == "hs-fest")
        row["officialSite"] = "https://www.facebook.com/people/HS-FEST/61570360487821/"
        with self.assertRaises(ValueError):
            validated_roster(doc, TODAY)

    def test_history_must_match_both_fixed_public_snapshots(self):
        doc = historical()
        visits = []
        roster, status = load_verified_roster(
            TODAY, fetch_json=lambda url: (visits.append(url), deepcopy(doc))[1])
        self.assertEqual(visits, [HISTORY_PAGES, HISTORY_GIT])
        self.assertEqual(len(roster), 25)
        self.assertEqual(status, "CONSISTENT")
        visits.clear()
        def divergent(url):
            visits.append(url)
            data = deepcopy(doc)
            if url == HISTORY_GIT:
                data["knownFestivals"][0]["name"] = "Forged Festival"
            return data
        roster, status = load_verified_roster(TODAY, fetch_json=divergent)
        self.assertEqual(roster, {})
        self.assertEqual(status, "DIVERGENT")
        self.assertEqual(visits, [HISTORY_PAGES, HISTORY_GIT])

    def test_historical_page_cannot_be_redirected_or_reassigned_by_catalogue(self):
        cases = (
            ("officialSite", "https://example.evil/admin"),
            ("name", "Fake As One Fest"),
            ("lastKnownYear", 2027),
            ("startDate", "2027-06-01"),
            ("region", "Paris"),
        )
        for field, value in cases:
            with self.subTest(field=field):
                doc = historical()
                doc["knownFestivals"][0][field] = value
                with self.assertRaises(ValueError):
                    validated_roster(doc, TODAY)
        doc = historical()
        doc["knownFestivals"].append(deepcopy(doc["knownFestivals"][0]))
        with self.assertRaises(ValueError):
            validated_roster(doc, TODAY)
        doc = historical()
        doc["knownFestivals"].pop()
        with self.assertRaises(ValueError):
            validated_roster(doc, TODAY)

    def test_approved_urls_exactly_match_checked_historical_catalogue(self):
        import json
        from pathlib import Path
        source = Path(__file__).resolve().parents[1] / (
            "docs/grossesondes/festival-history.json")
        archive = json.loads(source.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(archive["knownFestivals"]), len(APPROVED))
        selected = {row["slug"]: row for row in archive["knownFestivals"]
                    if row.get("slug") in APPROVED}
        self.assertEqual(set(selected), set(APPROVED))
        for slug, (name, region, url) in APPROVED.items():
            with self.subTest(slug=slug):
                row = selected[slug]
                self.assertEqual(row["name"], name)
                # The publisher's region comparator normalizes typographic
                # apostrophes in Provence-Alpes-Côte d'Azur.
                from source_qualification import normalized
                self.assertEqual(normalized(row["region"]), normalized(region))
                self.assertEqual(row["officialSite"], url)
                self.assertEqual(row["lastKnownYear"], 2026)

    def test_visible_preposed_three_day_poster_of_festival_666(self):
        # Reproduces a current first-party homepage layout, but the HTML is
        # synthetic and the resulting date must NOT become public evidence.
        homepage = ('<main><h1>13 - 14 - 15 | AOUT | 2027</h1>'
                    '<button>RÉSERVER</button>'
                    '<p>le festival de metal en nouvelle aquitaine '
                    'bienvenue au <strong>Festival 666</strong></p></main>')
        years, _ = visible_future_years("Festival 666", homepage, TODAY)
        self.assertEqual(years, [2027])
        hints = visible_future_date_hints(
            "Festival 666", homepage, TODAY, 2027)
        self.assertEqual(len(hints), 1)
        self.assertEqual((hints[0]["start_date_hint"],
                          hints[0]["end_date_hint"]),
                         ("2027-08-13", "2027-08-15"))
        self.assertFalse(hints[0]["edition_dates_verified"])
        self.assertFalse(hints[0]["publication_authorized"])
        roster = validated_roster(historical(), TODAY)
        s = state()
        checks = scan(s, {"festival-666": roster["festival-666"]},
                      TODAY, fetch=lambda _: homepage)
        self.assertEqual(checks[0]["status"], "YEAR_MENTION_REVIEW_ONLY")
        queue = build_queue(s, report(), [], TODAY)
        self.assertEqual(queue["publications"], 0)
        self.assertEqual(queue["historical_homepage_date_hints_private"], 1)
        self.assertFalse(queue["dossiers"][0]["publication_authorized"])

    def test_preposed_poster_never_borrows_neighbor_or_invalid_dates(self):
        bad_html = [
            ('<main><h1>13 14 15 aout 2027</h1>'
             '<p>autre festival puis bienvenue au Festival 666</p></main>'),
            ('<main><h1>13 14 16 aout 2027</h1>'
             '<p>le festival de metal bienvenue au Festival 666</p></main>'),
            ('<main><h1>13 14 15 aout 2026</h1>'
             '<p>le festival de metal bienvenue au Festival 666</p></main>'),
            ('<main><script>13 14 15 aout 2027</script>'
             '<p>le festival de metal bienvenue au Festival 666</p></main>'),
        ]
        for body in bad_html:
            with self.subTest(body=body):
                try:
                    years, _ = visible_future_years("Festival 666", body, TODAY)
                    self.assertEqual(years, [])
                    self.assertEqual(visible_future_date_hints(
                        "Festival 666", body, TODAY, 2027), [])
                except ValueError:  # no visible candidate is validly inconclusive
                    pass

    def test_visible_explicit_year_near_identity_is_not_a_date_proof(self):
        name = "As One Fest"
        html = ('<main><h1>As One Fest</h1>'
                '<p>As One Fest 2027 : suivez nos annonces officielles.</p></main>')
        years, digest = visible_future_years(name, html, TODAY)
        self.assertEqual(years, [2027])
        self.assertEqual(len(digest), 64)
        for bad in (
            '<h1>As One Fest</h1><p>Dernière édition 2026 seulement.</p>',
            '<h1>As One Fest</h1><script>As One Fest 2027</script>',
            '<h1>As One Fest</h1><div hidden>As One Fest 2027</div>',
            '<h1>As One Fest</h1><div aria-hidden="true">As One Fest 2027</div>',
            ('<head><title>As One Fest 2027</title></head><body>'
             '<h1>As One Fest</h1><p>Édition historique de 2026.</p></body>'),
            ('<body><nav>As One Fest 2027</nav><main><h1>As One Fest</h1>'
             '<p>Archives de 2026 seulement.</p></main></body>'),
            ('<body><h1>As One Fest</h1><p>Archives 2026 uniquement.</p>'
             '<footer>As One Fest 2027</footer></body>'),
            '<h1>Autre festival 2027</h1><p>As One Fest saison 2026.</p>',
            '<h1>As One Fest</h1><p>Copyright 2027, tous droits réservés.</p>',
        ):
            with self.subTest(html=bad):
                try:
                    result, _ = visible_future_years(name, bad, TODAY)
                    self.assertEqual(result, [])
                except ValueError:  # little visible body is deliberately inconclusive
                    pass

    def test_two_future_years_do_not_create_an_ambiguous_dossier(self):
        roster = validated_roster(historical(), TODAY)
        s = state()
        who = {"As One Fest"}
        # This name is present only on its own first-party homepage.
        def fetch(url):
            match = next(x for x in roster.values() if x["url"] == url)
            if match["name"] in who:
                return ('<p>As One Fest 2027. As One Fest 2028. '
                        'Plus d’informations sur le festival.</p>')
            return '<p>Festival passé en 2026. Actualités à suivre.</p>'
        out = scan(s, {"as-one-fest": roster["as-one-fest"]},
                   TODAY, fetch=fetch)
        self.assertEqual(out[0]["status"], "AMBIGUOUS_YEARS_REVIEW_ONLY")
        self.assertEqual(validated_hints(s, TODAY), [])

    def test_rotation_only_fetches_approved_urls_under_budget(self):
        roster = validated_roster(historical(), TODAY)
        s = state()
        visited = []
        def fetch(url):
            visited.append(url)
            entry = next(x for x in roster.values() if x["url"] == url)
            return ('<p>' + entry["name"] + ' 2027. Édition à suivre '
                    'sur le site de l’événement.</p>')
        first = scan(s, roster, TODAY, fetch=fetch)
        second = scan(s, roster, TODAY, fetch=fetch)
        self.assertEqual(len(first), 4)
        self.assertEqual(len(second), 4)
        self.assertEqual(len(visited), 8)
        self.assertEqual(len(set(visited)), 8)
        self.assertEqual(set(visited).difference({x["url"] for x in roster.values()}), set())
        self.assertEqual(len(validated_hints(s, TODAY)), 8)
        self.assertEqual(scan(s, roster, TODAY, fetch=fetch, limit=0), [])
        self.assertEqual(len(visited), 8)

    def test_failed_recheck_removes_previously_seen_future_year(self):
        roster = validated_roster(historical(), TODAY)
        entry = roster["as-one-fest"]
        s = state()
        scan(s, {"as-one-fest": entry}, TODAY, fetch=lambda _: (
            "<h1>As One Fest 2027</h1><p>Nouvelles annonces très prochainement.</p>"))
        self.assertEqual(len(validated_hints(s, TODAY)), 1)
        seen = []
        def fail(url):
            seen.append(url)
            raise OSError("site indisponible")
        out = scan(s, {"as-one-fest": entry}, TOMORROW, fetch=fail)
        self.assertEqual(seen, [entry["url"]])
        self.assertEqual(out[0]["status"], "UNAVAILABLE")
        self.assertEqual(validated_hints(s, TOMORROW), [])

    def test_winter_and_summer_future_dates_are_separate_unverified_clues(self):
        html = ('<main><h1>LES GUEULES DE BOIS PRÉSENTENT WINTER 2027</h1>'
                '<p>SAMEDI 13 FÉVRIER 2027 à Légna (39)</p>'
                '<h2>LES GUEULES DE BOIS ÉTÉ 2027</h2>'
                '<p>19–21 août 2027 à Légna (Jura)</p></main>')
        clues = visible_future_date_hints(
            "Les Gueules de Bois", html, TODAY, 2027)
        self.assertEqual(len(clues), 2)
        self.assertEqual(
            [(x["start_date_hint"], x["end_date_hint"], x["season_hint"])
             for x in clues],
            [("2027-02-13", "2027-02-13", "winter"),
             ("2027-08-19", "2027-08-21", "summer")])
        self.assertTrue(all(x["edition_dates_verified"] is False for x in clues))
        self.assertTrue(all(x["publication_authorized"] is False for x in clues))

    def test_visible_year_before_a_short_date_without_own_year_is_hint_only(self):
        html = ('<main><h1>Les Gueules de Bois été 2027</h1>'
                '<p>19–21 août à Légna (Jura). Informations et billetterie.</p></main>')
        clues = visible_future_date_hints(
            "Les Gueules de Bois", html, TODAY, 2027)
        self.assertEqual([(x["start_date_hint"], x["end_date_hint"])
                          for x in clues], [("2027-08-19", "2027-08-21")])

    def test_website_archive_and_foreign_event_are_not_future_dates(self):
        for html in (
            "<main><h1>As One Fest édition 2026</h1><p>13 juin 2026</p></main>",
            "<main><h1>As One Fest 2027</h1><p>40 février 2027</p></main>",
            "<main><h1>As One Fest 2027</h1><p>31 février 2027</p></main>",
            "<main><h1>As One Fest 2027</h1><p>19 au 2 août 2027</p></main>",
            "<main><h1>As One Fest 2027</h1><p>Autre festival 19 août 2027</p></main>",
            ('<head><title>As One Fest 13 juin 2027</title></head>'
             '<main>As One Fest dates à venir ; restez à l’écoute.</main>'),
            '<main><h1>As One Fest 2027</h1><script>13 juin 2027</script></main>',
        ):
            with self.subTest(html=html):
                try:
                    self.assertEqual(visible_future_date_hints(
                        "As One Fest", html, TODAY, 2027), [])
                except ValueError:
                    pass

    def test_summer_heading_cannot_borrow_february_from_winter_section(self):
        # Regression for the actual 2026-11-10 private contradiction:
        # 2027-02-13 was wrongly attached to season_hint=summer.
        html = ('<main><h1>Les Gueules de Bois été 2027</h1>'
                '<p>Les infos arrivent pour le festival de cet été.</p>'
                '<h2>Hiver 2027</h2><p>Samedi 13 février 2027 à Légna.</p>'
                '</main>')
        self.assertEqual(visible_future_date_hints(
            "Les Gueules de Bois", html, TODAY, 2027), [])

    def test_three_day_summer_date_is_not_truncated(self):
        html = ('<main><h1>Les Gueules de Bois été 2027</h1>'
                '<p>19, 20 & 21 août 2027 à Légna (Jura).</p></main>')
        hints = visible_future_date_hints(
            "Les Gueules de Bois", html, TODAY, 2027)
        self.assertEqual([(x["start_date_hint"], x["end_date_hint"],
                           x["season_hint"]) for x in hints],
                         [("2027-08-19", "2027-08-21", "summer")])

    def test_three_day_range_with_year_before_dates(self):
        html = ('<main><h1>Les Gueules de Bois été 2027</h1>'
                '<p>19 · 20 · 21 août à Légna.</p></main>')
        hints = visible_future_date_hints(
            "Les Gueules de Bois", html, TODAY, 2027)
        self.assertEqual([(x["start_date_hint"], x["end_date_hint"])
                          for x in hints], [("2027-08-19", "2027-08-21")])

    def test_cross_section_winter_summer_dates_remain_distinct(self):
        html = ('<main><h1>Les Gueules de Bois hiver 2027</h1>'
                '<p>13 février 2027, Légna.</p>'
                '<h2>Les Gueules de Bois été 2027</h2>'
                '<p>19, 20 et 21 août 2027 à Légna.</p></main>')
        hints = visible_future_date_hints(
            "Les Gueules de Bois", html, TODAY, 2027)
        self.assertEqual([(x["start_date_hint"], x["end_date_hint"],
                           x["season_hint"]) for x in hints],
                         [("2027-02-13", "2027-02-13", "winter"),
                          ("2027-08-19", "2027-08-21", "summer")])
        self.assertTrue(all(x["publication_authorized"] is False for x in hints))

    def test_incoherent_persisted_season_fails_closed(self):
        roster = validated_roster(historical(), TODAY)
        s = state()
        scan(s, {"as-one-fest": roster["as-one-fest"]}, TODAY,
             fetch=lambda _: ('<main><h1>As One Fest 2027</h1>'
                              '<p>13 février 2027. Actualités.</p></main>'))
        row = s["historical_future_edition_hints_private"]["as-one-fest"]
        self.assertEqual(len(row["date_hints_review_only"]), 1)
        row["date_hints_review_only"][0]["season_hint"] = "summer"
        self.assertEqual(validated_hints(s, TODAY), [])

    def test_gros_tonneau_real_poster_header_becomes_review_only_date_hint(self):
        # Homepage on 2026-11-11: the poster announces 07.08 Mai 2027;
        # detailed information pages still describe edition 2026.
        html = ('<main><h1>Le Gros Tonneau Festival</h1>'
                '<p>.07.08 Mai 2027</p>'
                '<h2>Replonge dans le millésime 2026 du GROS TONNEAU !</h2>'
                '<p>Nous préparons une jolie 6ème cuvée, à Artonne.</p></main>')
        years, _ = visible_future_years("Le Gros Tonneau", html, TODAY)
        self.assertEqual(years, [2027])
        hints = visible_future_date_hints("Le Gros Tonneau", html, TODAY, 2027)
        self.assertEqual([(h["start_date_hint"], h["end_date_hint"],
                           h["season_hint"]) for h in hints],
                         [("2027-05-07", "2027-05-08", None)])
        self.assertTrue(all(h["review_only"] and not h["publication_authorized"]
                            and not h["edition_dates_verified"] for h in hints))
        roster = validated_roster(historical(), TODAY)
        state_private = state()
        visited = []
        scan(state_private, {"le-gros-tonneau": roster["le-gros-tonneau"]},
             TODAY, fetch=lambda url: (visited.append(url), html)[1])
        self.assertEqual(visited, ["https://legrostonneau-festival.fr/"])
        queue = build_queue(state_private, report(), [], TODAY)
        self.assertEqual(queue["historical_homepage_date_hints_private"], 1)
        self.assertEqual(queue["candidate_dossiers_count"], 1)
        self.assertEqual(queue["publications"], 0)
        self.assertFalse(queue["dossiers"][0]["safe_to_publish"])
        self.assertEqual(queue["dossiers"][0]
                         ["historical_homepage_date_hints_review_only"][0]
                         ["start_date_hint"], "2027-05-07")

    def test_zero_padded_days_before_and_after_year(self):
        cases = (
            '<main>Le Gros Tonneau 2027. 07 et 08 mai 2027, Artonne.</main>',
            '<main>Le Gros Tonneau 2027. 2027, 07 au 08 mai à Artonne.</main>',
            '<main>Le Gros Tonneau festival 07.08 mai 2027 à Artonne.</main>',
        )
        for html in cases:
            with self.subTest(html=html):
                hints = visible_future_date_hints(
                    "Le Gros Tonneau", html, TODAY, 2027)
                self.assertEqual([(h["start_date_hint"], h["end_date_hint"])
                                  for h in hints], [("2027-05-07", "2027-05-08")])

    def test_poster_heading_cannot_borrow_other_events_dates(self):
        cases = (
            '<main>Le Gros Tonneau 2027. Autre festival 07.08 mai 2027.</main>',
            '<main>Le Gros Tonneau festival 07.08 mai 2026. 2027 bientôt.</main>',
            '<main>Le Gros Tonneau festival <nav>07.08 mai 2027</nav>'
            ' <p>Actualités et surprises très prochainement.</p></main>',
            '<head><title>Le Gros Tonneau 07.08 mai 2027</title></head>'
            '<main>Le Gros Tonneau, nouvelles annonces bientôt.</main>',
            '<main>Le Gros Tonneau <script>07.08 mai 2027</script>'
            '<p>Actualités 2026 à Artonne.</p></main>',
        )
        for html in cases:
            with self.subTest(html=html):
                try:
                    hints = visible_future_date_hints(
                        "Le Gros Tonneau", html, TODAY, 2027)
                    self.assertEqual(hints, [])
                except ValueError:
                    pass

    def test_poster_date_invalid_day_and_year_are_not_fabricated(self):
        cases = (
            '<main>Le Gros Tonneau 31.32 mai 2027 — Artonne.</main>',
            '<main>Le Gros Tonneau 07.08 mai 2028 — Artonne.</main>',
            '<main>Le Gros Tonneau 07.08 mai 2026 — Artonne.</main>',
        )
        for html in cases:
            with self.subTest(html=html):
                try:
                    self.assertEqual(visible_future_date_hints(
                        "Le Gros Tonneau", html, TODAY, 2027), [])
                except ValueError:
                    pass

    def test_date_hints_join_private_queue_but_never_produce_publication(self):
        roster = validated_roster(historical(), TODAY)
        s = state()
        scan(s, {"les-gueules-de-bois": roster["les-gueules-de-bois"]},
             TODAY, fetch=lambda _: (
                 '<main><h1>Les Gueules de Bois winter 2027</h1>'
                 '<p>Samedi 13 février 2027 à Légna.</p>'
                 '<h2>Les Gueules de Bois été 2027</h2>'
                 '<p>19–21 août 2027 à Légna.</p></main>'))
        hints = validated_hints(s, TODAY)
        self.assertEqual(len(hints), 1)
        self.assertEqual(len(hints[0]["date_hints_review_only"]), 2)
        queue = build_queue(s, report(), [], TODAY)
        self.assertEqual(queue["historical_homepage_date_hints_private"], 2)
        self.assertEqual(queue["historical_homepage_dossiers_private"], 1)
        self.assertEqual(queue["publications"], 0)
        self.assertFalse(queue["dossiers"][0]["safe_to_publish"])
        self.assertFalse(queue["dossiers"][0]["publication_authorized"])
        self.assertEqual(queue["dossiers"][0]["date_hints"], [])
        self.assertEqual(len(queue["dossiers"][0]
                             ["historical_homepage_date_hints_review_only"]), 2)

    def test_forged_private_dates_fail_closed_and_do_not_join_queue(self):
        roster = validated_roster(historical(), TODAY)
        s = state()
        scan(s, {"as-one-fest": roster["as-one-fest"]}, TODAY,
             fetch=lambda _: ('<main><h1>As One Fest 2027</h1>'
                              '<p>13 juin 2027. Informations.</p></main>'))
        record = s["historical_future_edition_hints_private"]["as-one-fest"]
        valid = deepcopy(record)
        self.assertEqual(len(valid["date_hints_review_only"]), 1)
        for patch in (
            {"start_date_hint": "2026-06-13"},
            {"end_date_hint": "2028-06-13"},
            {"publication_authorized": True},
            {"edition_dates_verified": True},
            {"season_hint": "winter/summer"},
            {"start_date_hint": "2027-02-31"},
        ):
            with self.subTest(patch=patch):
                poisoned = deepcopy(valid)
                poisoned["date_hints_review_only"][0].update(patch)
                s["historical_future_edition_hints_private"]["as-one-fest"] = poisoned
                self.assertEqual(validated_hints(s, TODAY), [])
                q = build_queue(s, report(), [], TODAY)
                self.assertEqual(q["candidate_dossiers_count"], 0)
        s["historical_future_edition_hints_private"]["as-one-fest"] = valid
        self.assertEqual(len(validated_hints(s, TODAY)), 1)

    def test_private_poison_cannot_create_fetch_destination_or_published_entry(self):
        roster = validated_roster(historical(), TODAY)
        s = state()
        bad = {"slug": "bad", "name": "Bad", "region": "Occitanie",
               "url": "https://evil.example/admin"}
        with self.assertRaises(ValueError):
            scan(s, {"bad": bad}, TODAY, fetch=lambda url: self.fail(url))
        scan(s, {"as-one-fest": roster["as-one-fest"]}, TODAY, fetch=lambda _: (
            "<main><h1>As One Fest 2027</h1><p>Réservez cette année.</p></main>"))
        s["historical_future_edition_hints_private"]["evil"] = {
            "source_url": "https://evil.example/admin",
            "name_hint": "Evil Metal Fest 2027",
            "edition_year_hint": 2027, "publication_authorized": True}
        s["historical_future_edition_hints_private"]["barbeuk-metal-fest"] = dict(
            s["historical_future_edition_hints_private"]["as-one-fest"],
            source_url="https://evil.example/admin")
        valid = validated_hints(s, TODAY)
        self.assertEqual([x["slug"] for x in valid], ["as-one-fest"])
        queue = build_queue(s, report(), [], TODAY)
        self.assertEqual(queue["candidate_dossiers_count"], 1)
        self.assertEqual(queue["historical_homepage_dossiers_private"], 1)
        d = queue["dossiers"][0]
        self.assertEqual(d["sources"][0]["kind"], "HISTORICAL_HOMEPAGE_YEAR_HINT")
        self.assertEqual(d["sources"][0]["url"], roster["as-one-fest"]["url"])
        self.assertFalse(d["publication_authorized"])
        self.assertFalse(d["safe_to_publish"])
        self.assertEqual(queue["publications"], 0)
        self.assertEqual(queue["network_requests"], 0)
        # If archive integrity has failed, no stale archived source may join.
        queue = build_queue(s, report(archive="DIVERGENT"), [], TODAY)
        self.assertEqual(queue["candidate_dossiers_count"], 0)
        self.assertEqual(queue["historical_homepage_year_hints_private"], 0)


if __name__ == "__main__":
    unittest.main()
