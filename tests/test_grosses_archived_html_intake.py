"""Synthetic offline tests of archived festival admission (no private secrets)."""
from __future__ import annotations

import copy
from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import grossesondes_archived_html_intake as engine
from grossesondes_cloud_sync import collect_registered_edition_sources
from grossesondes_structured_edition import (
    ARCHIVED_HTML_PROOF_MODE, validate_archived_structured_edition,
)

MOZHELL = (
    '<html><body><article><h2>Nouvelle édition</h2>'
    '<p>Le <strong>MozHell Open Air</strong> revient les '
    '<strong>23, 24 et 25 juillet 2027</strong> à Insming.</p>'
    '</article></body></html>'
)
SIXSIXSIX = (
    '<html><body><nav>Festival 666</nav><main>'
    '<h1>13 - 14 - 15 | AOUT | 2027</h1>'
    '<p>Bienvenue au Festival 666</p></main></body></html>'
)


def historic(slug, name, site, start, end):
    return {
        "slug": slug, "name": name, "officialSite": site,
        "lastKnownYear": 2026, "startDate": start, "endDate": end,
        "lineup": ["Old Act"], "lat": 48.0, "lon": 5.0,
        "venue": "Ancien lieu", "price": "Ancien tarif",
    }


MOZ = historic("mozhell-open-air", "MozHell Open Air",
              "https://www.mozhell.fr/fr/", "2026-07-24", "2026-07-26")
SIX = historic("festival-666", "Festival 666",
              "https://www.festival666.com/", "2026-08-07", "2026-08-09")


SUPERBOWL = historic("superbowl-of-hardcore", "Superbowl of Hardcore Festival",
                     "https://www.facetofaceconcert.com/", "2026-06-26", "2026-06-27")
WE_METAL = historic("we-metal-fest", "We Metal Fest",
                    "https://openagenda.com/fr/ile-de-france/events/we-metal-fest-2026",
                    "2026-04-04", "2026-04-05")
SUPERBOWL_URL = "https://www.jardinmoderne.org/agenda/superbowl-of-hardcore-2027/"
WE_METAL_URL = "https://billetterie.leplan.com/en/event/871004-we-metal-fest-2027"
# Reduced synthetic fixtures based on the visible date formats, not live proof.
SUPERBOWL_HTML = ("<main><h1>Superbowl of Hardcore 2027</h1>"
                  "<p>Du vendredi 25 au 26 juin 2027</p>"
                  "<p>Programmation et billetterie à venir.</p></main>")
WE_METAL_HTML = ("<main><h1>WE METAL FEST 2027</h1>"
                 "<p>Festival metal du vendredi 02 avril au dimanche 04 avril 2027.</p>"
                 "<p>Vendredi 2 avril 2027 : groupe A</p>"
                 "<p>Samedi 3 avril 2027 : groupe B</p>"
                 "<p>Dimanche 4 avril 2027 : groupe C</p></main>")


class AlternateArchiveRouteTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 14)
        self.archive = {r["slug"]: copy.deepcopy(r) for r in (SUPERBOWL, WE_METAL)}

    def sources(self, state=None):
        return engine.generic_rotating_sources(
            self.archive, set(), set(), state if state is not None else {},
            self.today)

    def test_ticket_host_pause_falls_back_to_signed_site_and_expires(self):
        from datetime import timedelta
        from grossesondes_structured_edition import ARCHIVED_ALTERNATE_SOURCES
        for slug, reason, days in [
                ("languederock", "official_http_429", 2),
                ("le-bal-des-vauriens", "official_http_403", 3)]:
            route = ARCHIVED_ALTERNATE_SOURCES[slug, 2027]
            parent = dict(slug=slug, name=route["archiveName"], lastKnownYear=2026,
                          startDate="2026-04-04", endDate="2026-04-05",
                          officialSite=route["archiveSite"], source=route.get("archiveSource"),
                          organizer=route["archiveOrganizer"])
            state = {}
            def select(day):
                return engine.generic_rotating_sources(
                    {slug: parent}, set(), set(), state, self.today + timedelta(days=day))
            self.assertTrue(select(0)[slug]["alternateOfficialRoute"])
            engine.pause_ticket_host(state, route["url"], reason, self.today)
            self.assertNotIn("https:", json.dumps(state))
            self.assertTrue(engine.ticket_paused(state, route["url"] + "/other", self.today))
            for offset in range(days):
                choices = select(offset)
                if parent["officialSite"]:
                    self.assertEqual(choices[slug]["proofUrl"], parent["officialSite"])
                    self.assertNotIn("alternateOfficialRoute", choices[slug])
                else:
                    self.assertNotIn(slug, choices)
            self.assertTrue(select(days)[slug]["alternateOfficialRoute"])
            self.assertFalse(engine.ticket_paused(state, "https://other.example/", self.today))

    def test_ticket_pause_ignores_unknown_errors_and_invalid_dates(self):
        site = "https://tickets.example/event"
        state = {}
        engine.pause_ticket_host(state, site, "official_http_500", self.today)
        self.assertEqual(state, {})
        for value in ("invalid", "2040-01-01", None, 123):
            state = {engine.TICKET_PAUSES: {engine.ticket_host_key(site): value}}
            self.assertFalse(engine.ticket_paused(state, site, self.today))

    def test_full_date_expression_does_not_fall_back_to_last_day(self):
        for text, expected in (
                ("du vendredi 02 avril au dimanche 04 avril 2027",
                 [(date(2027, 4, 2), date(2027, 4, 4))]),
                ("du 30 avril au 2 mai 2027",
                 [(date(2027, 4, 30), date(2027, 5, 2))]),
                ("du 31 avril au 4 mai 2027", []),
                ("du 2 avril 2026 au 4 avril 2027", []),
                ("du 10 avril au 2 avril 2027", [])):
            with self.subTest(text=text):
                self.assertEqual([(a, b) for _, _, a, b in engine.explicit_ranges(text, 2027)],
                                 expected)

    def test_registered_venue_and_box_office_dates_without_archive_mutation(self):
        original = copy.deepcopy(self.archive)
        sources = self.sources()
        for parent, url, html, dates in (
                (SUPERBOWL, SUPERBOWL_URL, SUPERBOWL_HTML, ("2027-06-25", "2027-06-26")),
                (WE_METAL, WE_METAL_URL, WE_METAL_HTML, ("2027-04-02", "2027-04-04"))):
            route = sources[parent["slug"]]
            self.assertEqual(route["proofUrl"], url)
            self.assertTrue(route["alternateOfficialRoute"])
            result = engine.candidate(parent, route, html, self.today)
            self.assertIsNotNone(result)
            self.assertEqual((result["startDate"], result["endDate"]), dates)
            self.assertEqual(result["originSlug"], parent["slug"])
            self.assertEqual(result["officialSite"], url)
            self.assertEqual(result["lineup"], [])
            self.assertFalse(result["showOnMap"])
            self.assertIsNone(result["venue"])
            self.assertIsNotNone(validate_archived_structured_edition(
                result, parent, html, self.today.isoformat(),
                proof_mode=ARCHIVED_HTML_PROOF_MODE))
        self.assertEqual(self.archive, original)

    def test_unregistered_parent_or_wrong_url_never_becomes_alternate_proof(self):
        spec = self.sources()[SUPERBOWL["slug"]]
        self.assertIsNone(engine.candidate(
            SUPERBOWL, dict(spec, proofUrl="https://evil.example/"), SUPERBOWL_HTML, self.today))
        self.assertIsNone(engine.candidate(
            dict(SUPERBOWL, officialSite="https://evil.example/"), spec, SUPERBOWL_HTML, self.today))
        result = engine.candidate(SUPERBOWL, spec, SUPERBOWL_HTML, self.today)
        result["officialSite"] = result["source"] = "https://evil.example/"
        result["evidence"] = [result["source"]]
        self.assertIsNone(validate_archived_structured_edition(
            result, SUPERBOWL, SUPERBOWL_HTML, self.today.isoformat(),
            proof_mode=ARCHIVED_HTML_PROOF_MODE))

    def test_conflicting_ranges_and_invented_span_are_rejected(self):
        spec = self.sources()[WE_METAL["slug"]]
        for html in (
                WE_METAL_HTML.replace("</main>", "<p>Du 8 au 9 avril 2027</p></main>"),
                WE_METAL_HTML.replace("du vendredi 02 avril au dimanche 04 avril 2027", "édition 2027"),
                WE_METAL_HTML.replace("Festival metal", "Festival annulé")):
            self.assertIsNone(engine.candidate(WE_METAL, spec, html, self.today))

    def test_independent_publisher_uses_exact_reviewed_route(self):
        result = engine.candidate(SUPERBOWL, self.sources()[SUPERBOWL["slug"]],
                                  SUPERBOWL_HTML, self.today)
        reads = []
        def alternate_fetch(url):
            reads.append(url)
            return SUPERBOWL_HTML
        def regular_fetch(url, **kwargs):
            self.fail("Unexpected ordinary fetch")
        sources = collect_registered_edition_sources(
            {"additions": [result]}, {}, regular_fetch, archived=self.archive,
            alternate_fetcher=alternate_fetch)
        self.assertEqual(reads, [SUPERBOWL_URL])
        self.assertEqual(sources["registered-edition:" + result["slug"]], SUPERBOWL_HTML)
        self.assertEqual(sources["registered-edition-proof-url:" + result["slug"]], SUPERBOWL_URL)

    def test_alternate_route_is_private_candidate_on_first_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "source-watch-state.json").write_text(json.dumps({
                "schema": "grossesondes.source-watch.v1"}), encoding="utf-8")
            patch = {"schema": "grossesondes.patch.v1", "generated_at": self.today.isoformat(),
                     "safe_to_publish": False, "source": {"festivals": {
                         "url": "https://grosses-ondes.fr/data/festivals.json",
                         "generatedAt": "2026-12-13", "count": 0}},
                     "additions": [], "updates": [], "history_additions": [],
                     "history_updates": [], "deferred": []}
            path = folder / ("patch-" + self.today.isoformat() + ".json")
            path.write_text(json.dumps(patch), encoding="utf-8")
            report = engine.run(folder, {"schema": 1, "festivals": []},
                                {"schema": 2, "knownFestivals": list(self.archive.values())},
                                self.today,
                                alternate_fetcher=lambda url: {
                                    SUPERBOWL_URL: SUPERBOWL_HTML, WE_METAL_URL: WE_METAL_HTML}[url])
            self.assertEqual(report["privateCandidatesAdded"], 2)
            self.assertEqual(report["publicWrites"], 0)
            rows = json.loads(path.read_text(encoding="utf-8"))["additions"]
            self.assertEqual({row["slug"] for row in rows},
                             {"superbowl-of-hardcore-2027", "we-metal-fest-2027"})


class ArchivedHtmlIntakeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.day1 = date(2026, 11, 17)
        self.day2 = date(2026, 11, 18)
        self.calendar = {"schema": 1, "generatedAt": "2026-11-14",
                         "festivals": []}
        self.history = {"schema": 2, "knownFestivals": [copy.deepcopy(MOZ),
                                                        copy.deepcopy(SIX)]}
        self.patch = {
            "schema": "grossesondes.patch.v1", "generated_at": "2026-11-17",
            "safe_to_publish": False,
            "source": {"festivals": {
                "url": "https://grosses-ondes.fr/data/festivals.json",
                "generatedAt": "2026-11-01", "count": 123}},
            "additions": [{"slug": "unrelated-preserved"}],
            "updates": [{"slug": "never-touched"}],
            "history_additions": [], "history_updates": [], "deferred": [],
        }
        (self.folder / "patch-2026-11-17.json").write_text(
            json.dumps(self.patch), encoding="utf-8")
        (self.folder / "source-watch-state.json").write_text(
            json.dumps({"schema": "grossesondes.source-watch.v1"}),
            encoding="utf-8")
        self.pages = {
            engine.PINNED_ARCHIVED_HTML_SOURCES["mozhell-open-air"]["proofUrl"]:
                MOZHELL,
            engine.PINNED_ARCHIVED_HTML_SOURCES["festival-666"]["proofUrl"]:
                SIXSIXSIX,
        }
        self.visits = []

    def fetch(self, url, *, registered=False, raw=False):
        self.visits.append((url, registered, raw))
        return self.pages[url]

    def test_private_archive_coverage_counts_attempts_without_source_leakage(self):
        # A public runner must track breadth beyond the last 40 diagnostics,
        # but its private state must never save URLs, HTML or response bodies.
        engine.run(self.folder, self.calendar, self.history,
                   self.day1, self.fetch)
        state = json.loads((self.folder / "source-watch-state.json").read_text())
        coverage = state["archived_html_source_coverage_private"]
        self.assertEqual(coverage["historical_records"], 2)
        self.assertEqual(coverage["first_party_https_sources"], 2)
        self.assertEqual(coverage["sources_attempted_since_tracking"], 2)
        self.assertEqual(coverage["sources_attempted_past_7_days"], 2)
        self.assertEqual(coverage["sources_unattempted_since_tracking"], 0)
        self.assertEqual(coverage["tracking_started_on"], "2026-11-17")
        self.assertEqual(state["archived_html_source_attempted_private"], {
            "mozhell-open-air": "2026-11-17",
            "festival-666": "2026-11-17",
        })
        data = (self.folder / "source-watch-state.json").read_text()
        self.assertNotIn("www.festival666.com", data)
        self.assertNotIn("13 - 14 - 15", data)

    def test_denied_ticket_is_not_retried_on_next_run(self):
        from dns_pinned_https import OfficialHTTPStatusError
        from grossesondes_structured_edition import ARCHIVED_ALTERNATE_SOURCES
        slug = "languederock"
        route = ARCHIVED_ALTERNATE_SOURCES[slug, 2027]
        parent = dict(slug=slug, name=route["archiveName"], lastKnownYear=2026,
                      startDate="2026-04-04", endDate="2026-04-05",
                      officialSite=route["archiveSite"], organizer=route["archiveOrganizer"])
        history = {"schema": 2, "knownFestivals": [parent]}
        calls = []
        def denied(url):
            calls.append(url)
            raise OfficialHTTPStatusError(403)
        def original(url, **kwargs):
            calls.append(url)
            return "<p>No current dates</p>"
        for _ in range(2):
            engine.run(self.folder, self.calendar, history, self.day1,
                       fetcher=original, alternate_fetcher=denied)
        self.assertEqual(calls, [route["url"], parent["officialSite"]])
        state = json.loads((self.folder / "source-watch-state.json").read_text())
        self.assertTrue(engine.ticket_paused(state, route["url"], self.day2))

    def test_bounded_fetch_diagnostics_never_persist_body_or_urls(self):
        from dns_pinned_https import OfficialHTMLSizeError, OfficialHTTPStatusError
        import socket
        import ssl
        wrapped = OSError("private")
        wrapped.__cause__ = TimeoutError("private")
        for exc, reason in [
                (OfficialHTTPStatusError(403), "official_http_403"),
                (OfficialHTTPStatusError(429), "official_http_429"),
                (OfficialHTMLSizeError("private"), "official_html_size_rejected"),
                (wrapped, "official_fetch_timeout"),
                (socket.gaierror("private"), "official_dns_failed"),
                (ssl.SSLError("private"), "official_tls_failed"),
                (ValueError("Redirect left original HTTPS host"), "official_redirect_origin_rejected"),
                (ValueError("403 private"), "official_page_fetch_failed")]:
            self.assertEqual(engine.private_fetch_reason(exc), reason)
        def fetch(url, **kwargs):
            raise OfficialHTTPStatusError(403)
        engine.run(self.folder, self.calendar, self.history, self.day1, fetch)
        data = json.loads((self.folder / "source-watch-state.json").read_text())
        record = data["archived_html_proof_last_result_private"]["festival-666"]
        self.assertEqual(record, {"checked_on": self.day1.isoformat(), "result": "official_http_403"})

    def test_private_coverage_records_failed_attempt_but_not_success(self):
        error_url = engine.PINNED_ARCHIVED_HTML_SOURCES["festival-666"]["proofUrl"]
        def fetch(url, **kwargs):
            if url == error_url:
                raise OSError("could not reach official host")
            return self.fetch(url, **kwargs)
        engine.run(self.folder, self.calendar, self.history,
                   self.day1, fetch)
        state = json.loads((self.folder / "source-watch-state.json").read_text())
        self.assertEqual(state["archived_html_source_coverage_private"]
                         ["sources_attempted_since_tracking"], 2)
        self.assertEqual(state["archived_html_proof_last_result_private"]
                         ["festival-666"]["result"], "official_page_fetch_failed")
        self.assertNotIn("could not reach official host",
                         (self.folder / "source-watch-state.json").read_text())

    def test_private_diagnostic_identifies_year_visibility_without_leaking_html(self):
        url = engine.PINNED_ARCHIVED_HTML_SOURCES["festival-666"]["proofUrl"]
        cases = [
            ("<html><body><h1>Festival 666</h1>"
             "<p>Programmation 2027 prochainement</p></body></html>",
             "official_visible_year_without_parseable_range"),
            ("<html><head><script>const ann = '2027';</script></head>"
             "<body><h1>Festival 666</h1>Dates à annoncer</body></html>",
             "official_markup_year_without_visible_year"),
            ("<html><body><h1>Festival 666</h1>"
             "<p>Dates à confirmer</p></body></html>",
             "official_html_no_explicit_visible_future_range"),
        ]
        for page, code in cases:
            with self.subTest(code=code):
                self.pages[url] = page
                engine.run(self.folder, self.calendar, self.history,
                           self.day1, self.fetch)
                data = (self.folder / "source-watch-state.json").read_text()
                status = json.loads(data)["archived_html_proof_last_result_private"]
                self.assertEqual(status["festival-666"]["result"], code)
                self.assertNotIn("Programmation 2027", data)
                self.assertNotIn("const ann", data)
                self.assertNotIn("festival666.com", data)

    def test_private_diagnostic_distinguishes_missing_and_conflicting_ranges(self):
        url = engine.PINNED_ARCHIVED_HTML_SOURCES["festival-666"]["proofUrl"]
        for html, expected in (
            ("<html><body>Festival 666 : programme à venir</body></html>",
             "official_html_no_explicit_visible_future_range"),
            ("<html><body><h1>Festival 666</h1>"
             "<p>13, 14 et 15 août 2027</p>"
             "<p>20, 21 et 22 août 2027</p></body></html>",
             "official_html_conflicting_future_ranges"),
            ("<html><body><h1>Festival 666</h1><p>" + "x " * 400 +
             "13, 14 et 15 août 2027</p></body></html>",
             "official_html_range_identity_or_context_rejected"),
        ):
            with self.subTest(expected=expected):
                self.pages[url] = html
                engine.run(self.folder, self.calendar, self.history,
                           self.day1, self.fetch)
                state = json.loads((self.folder / "source-watch-state.json")
                                   .read_text())
                self.assertEqual(state["archived_html_proof_last_result_private"]
                                 ["festival-666"]["result"], expected)
                self.assertNotIn(html, json.dumps(state))
                self.assertFalse((self.folder / "patch-2026-11-18.json").exists())

    def test_private_diagnostic_identifies_missing_date_without_releasing_html(self):
        official = engine.PINNED_ARCHIVED_HTML_SOURCES["festival-666"]["proofUrl"]
        self.pages[official] = "<html><body>Festival 666 : programme à venir</body></html>"
        result = engine.run(self.folder, self.calendar, self.history,
                            self.day1, self.fetch)
        self.assertEqual(result["privateCandidatesAdded"], 0)
        statefile = self.folder / "source-watch-state.json"
        serialized = statefile.read_text(encoding="utf-8")
        state = json.loads(serialized)
        statuses = state["archived_html_proof_last_result_private"]
        self.assertEqual(statuses["festival-666"]["result"],
                         "official_html_no_explicit_visible_future_range")
        self.assertEqual(statuses["mozhell-open-air"]["result"],
                         "second_independent_day_pending")
        self.assertEqual(statuses["festival-666"]["checked_on"], "2026-11-17")
        self.assertNotIn("programme à venir", serialized)
        self.assertNotIn("www.festival666.com", serialized)
        self.assertFalse((self.folder / "patch-2026-11-18.json").exists())

    def test_private_diagnostic_distinguishes_official_fetch_error(self):
        fail_url = engine.PINNED_ARCHIVED_HTML_SOURCES["festival-666"]["proofUrl"]
        def denied(url, **kwargs):
            if url == fail_url:
                raise OSError("403 server error; private internal response")
            return self.fetch(url, **kwargs)
        result = engine.run(self.folder, self.calendar, self.history,
                            self.day1, denied)
        self.assertEqual(result["officialProofsEligible"], 1)
        state = (self.folder / "source-watch-state.json").read_text()
        self.assertEqual(json.loads(state)[
            "archived_html_proof_last_result_private"]["festival-666"]["result"],
            "official_page_fetch_failed")
        self.assertNotIn("403 server error", state)
        self.assertFalse(result["publicWrites"])

    def test_private_diagnostic_marks_second_day_append_and_duplicate(self):
        engine.run(self.folder, self.calendar, self.history, self.day1, self.fetch)
        engine.run(self.folder, self.calendar, self.history, self.day2, self.fetch)
        state = json.loads((self.folder / "source-watch-state.json").read_text())
        statuses = state["archived_html_proof_last_result_private"]
        self.assertEqual(statuses["festival-666"]["result"], "added_to_private_patch")
        self.assertEqual(statuses["mozhell-open-air"]["result"], "added_to_private_patch")
        engine.run(self.folder, self.calendar, self.history, self.day2, self.fetch)
        state = json.loads((self.folder / "source-watch-state.json").read_text())
        statuses = state["archived_html_proof_last_result_private"]
        self.assertEqual(statuses["festival-666"]["result"], "already_in_private_patch")
        self.assertEqual(statuses["mozhell-open-air"]["result"], "already_in_private_patch")

    def test_pinned_organizer_page_is_same_https_origin_and_path(self):
        valid = engine.pinned_first_party
        site = "https://www.mozhell.fr/fr/"
        self.assertTrue(valid(site,
            "https://www.mozhell.fr/fr/le-mozhell-est-de-retour-pour-une-nouvelle-edition-en-2027"))
        self.assertTrue(valid("https://www.festival666.com/",
                              "https://www.festival666.com/"))
        for unsafe in (
            "http://www.mozhell.fr/fr/news",
            "https://www.mozhell.fr.evil.example/fr/news",
            "https://www.mozhell.fr.evil.example/fr/",
            "https://www.mozhell.fr/other/news",
            "https://www.mozhell.fr/fr/../other",
            "https://www.mozhell.fr/fr/%2e%2e/other",
            "https://www.mozhell.fr/fr/news?url=evil",
            "https://www.mozhell.fr:444/fr/news",
            "https://username@www.mozhell.fr/fr/news",
        ):
            with self.subTest(unsafe=unsafe):
                self.assertFalse(valid(site, unsafe))

    def test_two_days_prove_two_archived_editions_without_inherited_fields(self):
        first = engine.run(
            self.folder, self.calendar, self.history, self.day1, self.fetch)
        self.assertEqual(first["privateCandidatesAdded"], 0)
        self.assertEqual(first["officialProofsEligible"], 2)
        self.assertFalse((self.folder / "patch-2026-11-18.json").exists())
        second = engine.run(
            self.folder, self.calendar, self.history, self.day2, self.fetch)
        self.assertEqual(second["privateCandidatesAdded"], 2)
        patch = json.loads((self.folder / "patch-2026-11-18.json").read_text())
        self.assertEqual(patch["additions"][0], self.patch["additions"][0])
        self.assertEqual(patch["updates"], self.patch["updates"])
        self.assertFalse(patch["safe_to_publish"])
        new = patch["additions"][1:]
        self.assertEqual({x["slug"] for x in new},
                         {"mozhell-open-air-2027", "festival-666-2027"})
        for proposal in new:
            self.assertEqual(proposal["proofMode"], ARCHIVED_HTML_PROOF_MODE)
            for key in ("city", "department", "region", "venue", "lat",
                        "lon", "price"):
                self.assertIsNone(proposal[key])
            self.assertFalse(proposal["showOnMap"])
            self.assertEqual(proposal["bands"], 0)
            self.assertEqual(proposal["lineup"], [])
            p = self.history["knownFestivals"][0 if proposal["originSlug"]
                                               == MOZ["slug"] else 1]
            expected_url = engine.PINNED_ARCHIVED_HTML_SOURCES[
                proposal["originSlug"]]["proofUrl"]
            self.assertIsNotNone(validate_archived_structured_edition(
                proposal, p, self.pages[expected_url],
                "2026-11-18", proof_mode=ARCHIVED_HTML_PROOF_MODE))
        self.assertTrue(all(registered and raw for _, registered, raw in self.visits))

    def test_rerun_cannot_duplicate_proposals(self):
        engine.run(self.folder, self.calendar, self.history,
                   self.day1, self.fetch)
        engine.run(self.folder, self.calendar, self.history,
                   self.day2, self.fetch)
        result = engine.run(self.folder, self.calendar, self.history,
                            self.day2, self.fetch)
        self.assertEqual(result["privateCandidatesAdded"], 0)
        patch = json.loads((self.folder / "patch-2026-11-18.json").read_text())
        self.assertEqual(len(patch["additions"]), 3)

    def test_unverified_or_hidden_2027_date_is_not_qualified(self):
        self.pages[engine.PINNED_ARCHIVED_HTML_SOURCES[
            "mozhell-open-air"]["proofUrl"]] = (
                "<html><body>MozHell Open Air "
                "<div hidden>23, 24 et 25 juillet 2027</div></body></html>")
        self.pages[engine.PINNED_ARCHIVED_HTML_SOURCES[
            "festival-666"]["proofUrl"]] = (
                "<html><body>Festival 666 annulé "
                "13 - 14 - 15 août 2027</body></html>")
        result = engine.run(self.folder, self.calendar, self.history,
                            self.day1, self.fetch)
        self.assertEqual(result["officialProofsEligible"], 0)

    def test_conflicting_dates_do_not_produce_partial_proposal(self):
        self.pages[engine.PINNED_ARCHIVED_HTML_SOURCES[
            "festival-666"]["proofUrl"]] += (
                '<p>Festival 666, 20 - 22 août 2027</p>')
        self.assertIsNone(engine.official_date(
            self.pages[engine.PINNED_ARCHIVED_HTML_SOURCES[
                "festival-666"]["proofUrl"]], SIX, 2027))

    def test_previous_year_or_different_parent_blocks(self):
        other = copy.deepcopy(self.history)
        other["knownFestivals"][0]["officialSite"] = "https://other.example/"
        other["knownFestivals"][1]["lastKnownYear"] = 2025
        result = engine.run(self.folder, self.calendar, other,
                            self.day1, self.fetch)
        self.assertEqual(result["officialProofsEligible"], 0)
        self.assertEqual(self.visits, [])

    def test_publisher_rechecks_only_pinned_page_not_patch_supplied_url(self):
        proposal = engine.candidate(
            MOZ, engine.PINNED_ARCHIVED_HTML_SOURCES["mozhell-open-air"],
            MOZHELL, self.day1)
        proposal["evidence"] = ["https://evil.example/danger"]
        urls = []
        def fetch(url, **kwargs):
            urls.append(url)
            return MOZHELL
        result = collect_registered_edition_sources(
            {"additions": [proposal]}, {}, fetcher=fetch,
            archived={"mozhell-open-air": MOZ})
        pinned = engine.PINNED_ARCHIVED_HTML_SOURCES[
            "mozhell-open-air"]["proofUrl"]
        self.assertEqual(urls, [pinned])
        self.assertEqual(result["registered-edition:"+proposal["slug"]], MOZHELL)
        self.assertEqual(result["registered-edition-proof-url:"+proposal["slug"]],
                         pinned)
        self.assertNotIn("evil.example", str(urls))

    def test_browser_rendered_archive_requires_real_second_calendar_day(self):
        official = engine.PINNED_ARCHIVED_HTML_SOURCES["festival-666"]["proofUrl"]
        self.pages[official] = (
            "<html><head><script>window.year = 2027;</script></head>"
            "<body><h1>Festival 666</h1><p>Dates annoncées</p></body></html>"
        )
        visits = []
        def render(url):
            visits.append(url)
            return SIXSIXSIX

        first = engine.run(self.folder, self.calendar, self.history,
                           self.day1, self.fetch, browser_fetcher=render)
        self.assertEqual(first["privateCandidatesAdded"], 0)
        status = json.loads((self.folder / "source-watch-state.json").read_text())
        self.assertEqual(status["archived_html_proof_last_result_private"]
                         ["festival-666"]["result"], "second_independent_day_pending")
        second_same_day = engine.run(self.folder, self.calendar, self.history,
                                     self.day1, self.fetch, browser_fetcher=render)
        self.assertEqual(second_same_day["privateCandidatesAdded"], 0)
        second = engine.run(self.folder, self.calendar, self.history,
                            self.day2, self.fetch, browser_fetcher=render)
        self.assertEqual(second["privateCandidatesAdded"], 2)
        patch = json.loads((self.folder / "patch-2026-11-18.json").read_text())
        browser_row = next(x for x in patch["additions"]
                           if x["slug"] == "festival-666-2027")
        self.assertEqual(browser_row["proofMode"],
                         engine.ARCHIVED_BROWSER_PROOF_MODE)
        self.assertFalse(browser_row["showOnMap"])
        self.assertIsNone(browser_row["lat"])
        self.assertIsNone(browser_row["city"])
        self.assertEqual(browser_row["lineup"], [])
        self.assertTrue(all(url == official for url in visits))
        self.assertNotIn("www.festival666.com",
                         (self.folder / "source-watch-state.json").read_text())

    def test_browser_cannot_override_conflicting_visible_official_dates(self):
        official = engine.PINNED_ARCHIVED_HTML_SOURCES["festival-666"]["proofUrl"]
        self.pages[official] = SIXSIXSIX + "<p>20, 21 et 22 août 2027</p>"
        attempts = []
        result = engine.run(
            self.folder, self.calendar, self.history, self.day1, self.fetch,
            browser_fetcher=lambda url: attempts.append(url) or SIXSIXSIX)
        self.assertEqual(result["officialProofsEligible"], 1)
        self.assertEqual(attempts, [])
        state = json.loads((self.folder / "source-watch-state.json").read_text())
        self.assertEqual(state["archived_html_proof_last_result_private"]
                         ["festival-666"]["result"],
                         "official_html_conflicting_future_ranges")

    def test_browser_unavailable_keeps_private_failure_only(self):
        official = engine.PINNED_ARCHIVED_HTML_SOURCES["festival-666"]["proofUrl"]
        self.pages[official] = (
            "<html><script>const year=2027;</script><body>"
            "Festival 666</body></html>"
        )
        def fail(url):
            raise OSError("Private browser network failure")
        engine.run(self.folder, self.calendar, self.history, self.day1,
                   self.fetch, browser_fetcher=fail)
        data = (self.folder / "source-watch-state.json").read_text()
        self.assertEqual(json.loads(data)[
            "archived_html_proof_last_result_private"]["festival-666"]["result"],
            "official_browser_render_unavailable")
        self.assertNotIn("Private browser network failure", data)
        self.assertNotIn("festival666.com", data)

    def test_publisher_browser_403_is_independent_from_raw_http(self):
        proof = {"officialSite": SIX["officialSite"], "year": 2027}
        proposed = engine.candidate(SIX, proof, SIXSIXSIX, self.day1)
        self.assertIsNotNone(proposed)
        proposed["proofMode"] = engine.ARCHIVED_BROWSER_PROOF_MODE
        attempted = []
        def blocked(url, **kwargs):
            attempted.append(("raw", url))
            raise OSError("HTTP 403 PRIVATE_SECRET")
        def rendered(url):
            attempted.append(("browser", url))
            return SIXSIXSIX
        found = collect_registered_edition_sources(
            {"additions": [proposed]}, {}, archived={SIX["slug"]: SIX},
            fetcher=blocked, browser_fetcher=rendered)
        self.assertEqual(attempted,
                         [("raw", SIX["officialSite"]),
                          ("browser", SIX["officialSite"])])
        self.assertEqual(found["registered-edition:" + proposed["slug"]],
                         SIXSIXSIX)
        self.assertTrue(found["registered-edition-browser-verified:"
                              + proposed["slug"]])
        self.assertNotIn("PRIVATE_SECRET", str(found))

    def test_publisher_browser_cannot_override_accessible_contradictory_raw(self):
        proposed = engine.candidate(
            SIX, {"officialSite": SIX["officialSite"], "year": 2027},
            SIXSIXSIX, self.day1)
        proposed["proofMode"] = engine.ARCHIVED_BROWSER_PROOF_MODE
        found = collect_registered_edition_sources(
            {"additions": [proposed]}, {}, archived={SIX["slug"]: SIX},
            fetcher=lambda *a, **k: (
                SIXSIXSIX + "<p>Festival 666, 20 - 22 août 2027</p>"),
            browser_fetcher=lambda url: SIXSIXSIX)
        self.assertEqual(found["registered-edition:" + proposed["slug"]], "")
        self.assertNotIn("registered-edition-browser-verified:" + proposed["slug"],
                         found)

    def test_publisher_never_launches_chromium_inside_privileged_job(self):
        proposed = engine.candidate(
            SIX, {"officialSite": SIX["officialSite"], "year": 2027},
            SIXSIXSIX, self.day1)
        proposed["proofMode"] = engine.ARCHIVED_BROWSER_PROOF_MODE
        found = collect_registered_edition_sources(
            {"additions": [proposed]}, {}, archived={SIX["slug"]: SIX},
            fetcher=lambda *a, **k: SIXSIXSIX)
        self.assertEqual(found["registered-edition:" + proposed["slug"]], "")
        self.assertFalse(found.get("registered-edition-browser-verified:"
                                   + proposed["slug"], False))

    def test_a_gap_in_daily_observation_resets_continuity(self):
        engine.run(self.folder, self.calendar, self.history,
                   self.day1, self.fetch)
        later = engine.run(self.folder, self.calendar, self.history,
                           date(2026, 11, 19), self.fetch)
        self.assertEqual(later["privateCandidatesAdded"], 0)

    def test_existing_public_row_not_reintroduced(self):
        self.calendar["festivals"].append({"slug":"mozhell-open-air-2027"})
        engine.run(self.folder, self.calendar, self.history,
                   self.day1, self.fetch)
        other = engine.run(self.folder, self.calendar, self.history,
                           self.day2, self.fetch)
        self.assertEqual(other["privateCandidatesAdded"], 1)
        patch = json.loads((self.folder / "patch-2026-11-18.json").read_text())
        self.assertNotIn("mozhell-open-air-2027",
                         [x["slug"] for x in patch["additions"]])


if __name__ == "__main__":
    unittest.main()
