"""Offline publisher contract for generic, never-coded institutional festivals."""
import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from grossesondes_institutional_edition import (
    PROOF_MODE, private_proposal, trusted_source, independently_fetch,
    independent_institutional_music_genre,
    validate_private_proposal, validate_independent,
    conflicts_with_signed_catalogue,
)
from grossesondes_cloud_sync import (
    collect_registered_institutional_sources, build_candidate,
)
from grossesondes_stage import stage
from test_grosses_stage import fixtures

TODAY = "2026-11-07"
INDEX = "https://agenda.montpellier.fr/"
DETAIL = "https://agenda.montpellier.fr/evenement/metal-des-garrigues-2027"
TITLE = "Festival Metal des Garrigues 2027"
INDEX_HTML = ('<main><a href="/evenement/metal-des-garrigues-2027">'
              'Festival Metal des Garrigues 2027</a></main>')
DETAIL_HTML = ('<main><h1>Festival Metal des Garrigues 2027</h1>'
               '<p>Les 4 et 5 juin 2027, festival de métal.</p></main>')


def proposed():
    return private_proposal({
        "index_url": INDEX, "index_page": INDEX,
        "url": DETAIL, "title": TITLE, "year": 2027,
    }, ("2027-06-04", "2027-06-05"), TODAY)


class InstitutionalPublisherTests(unittest.TestCase):
    def test_receipt_is_pinned_only_after_independent_stage_acceptance(self):
        import tempfile
        from unittest.mock import patch as mock_patch
        import grossesondes_cloud_sync as publisher
        from grossesondes_institutional_receipts import KEY, edition_digest
        p = proposed()
        cal, hist, private_patch = fixtures()
        private_patch["additions"] = [p]
        private_patch["updates"] = []
        snapshot = {"festivals.json": cal, "festival-history.json": hist}
        held, held_report = build_candidate(
            snapshot, snapshot, private_patch, {}, TODAY, trusted_published=True)
        self.assertNotIn(p["slug"], held_report["accepted_additions"])
        self.assertFalse(held_report.get("institutional_accepted_proofs"))
        sources = collect_registered_institutional_sources(
            private_patch, set(), TODAY,
            fetcher=lambda url: {INDEX: INDEX_HTML, DETAIL: DETAIL_HTML}[url])
        candidate, report = build_candidate(
            snapshot, snapshot, private_patch, sources, TODAY, trusted_published=True)
        self.assertEqual(report["accepted_additions"], [p["slug"]])
        proofs = report["institutional_accepted_proofs"]
        self.assertEqual(len(proofs), 1)
        row = next(r for r in candidate["festivals"] if r["slug"] == p["slug"])
        self.assertEqual(proofs[0]["editionDigest"], edition_digest(row))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "festivals.json"
            record = root / "published-head.json"
            prior_bytes = (json.dumps(cal, ensure_ascii=False, indent=2) + "\n").encode()
            path.write_bytes(prior_bytes)
            head = {"schema": "grossesondes.published-head.v1",
                    "genesisBlobSha": publisher.GENESIS_BLOB_SHA,
                    "currentBlobSha": publisher.git_blob_sha(prior_bytes),
                    "calendarCount": len(cal["festivals"]),
                    "generatedAt": cal["generatedAt"]}
            record.write_text(json.dumps(head), encoding="utf-8")
            with mock_patch.object(publisher, "ROOT", root), mock_patch.object(publisher, "PUBLISHED_HEAD", record):
                self.assertEqual(publisher.verify_published_head(cal), head)
                data = (json.dumps(candidate, ensure_ascii=False, indent=2) + "\n").encode()
                path.write_bytes(data)
                publisher.record_published_head(candidate, head,
                      previous_calendar=cal, institutional_proofs=proofs)
                pinned = publisher.verify_published_head(candidate)
                journal = pinned[KEY]
                self.assertEqual(journal["headBlobSha"], publisher.git_blob_sha(data))
                self.assertEqual(len(journal["receipts"]), 1)
                self.assertEqual(journal["receipts"][0]["publishedBlobSha"], pinned["currentBlobSha"])
                self.assertEqual(journal["receipts"][0]["slug"], p["slug"])
                self.assertNotIn(INDEX, json.dumps(journal))
                self.assertNotIn(DETAIL, json.dumps(journal))

    def test_music_category_is_only_a_lead_not_independent_genre_proof(self):
        from regional_festival_discovery import (
            candidate_links, MUSIC_CATEGORY_PENDING_SIGNAL)
        title = "Festival des Rivages 2027"
        detail = "https://agenda.montpellier.fr/evenement/festival-des-rivages-2027"
        index = ('<main><div>Musique / Concert '
                 '<a href="' + detail + '">' + title + '</a></div></main>')
        candidates = candidate_links(index, INDEX, TODAY)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["signal"], MUSIC_CATEGORY_PENDING_SIGNAL)
        spec = trusted_source(INDEX, INDEX, detail, title, TODAY)
        proposal = private_proposal(spec, ("2027-06-04", "2027-06-05"), TODAY)
        unqualified = ("<h1>Festival des Rivages 2027</h1>"
                       "<p>Les 4 et 5 juin 2027.</p>")
        visited = []
        def fetch(url, html):
            visited.append(url)
            return index if url == INDEX else html
        self.assertIsNone(independently_fetch(
            proposal, TODAY, fetch=lambda url: fetch(url, unqualified)))
        self.assertEqual(visited, [INDEX, detail])
        qualified = ("<h1>Festival des Rivages 2027</h1>"
                     "<p>Les 4 et 5 juin 2027, festival de métal.</p>")
        self.assertEqual(independently_fetch(
            proposal, TODAY, fetch=lambda url: fetch(url, qualified)),
            qualified)
        self.assertIsNotNone(validate_independent(proposal, qualified, TODAY))
        self.assertEqual(visited, [INDEX, detail, INDEX, detail])


    def test_primary_research_and_openagenda_signals_never_become_genre_proof(self):
        from unittest.mock import patch
        from regional_festival_discovery import (
            PRIMARY_CROSS_SIGNAL, CROSS_SOURCE_SIGNAL, ARCHIVE_SIGNAL)
        title = "Festibarock'in 2027"
        url = "https://agenda.montpellier.fr/evenement/festibarock-in-2027"
        index = '<main><a href="' + url + '">' + title + '</a></main>'
        detail = ("<main><h1>Festibarock'in 2027</h1>"
                  "<p>Les 25 et 26 juin 2027.</p></main>")
        proposed = private_proposal({
            "index_url": INDEX, "index_page": INDEX,
            "url": url, "title": title, "year": 2027,
        }, ("2027-06-25", "2027-06-26"), TODAY)
        self.assertIsNotNone(proposed)
        for weak in (PRIMARY_CROSS_SIGNAL, CROSS_SOURCE_SIGNAL, ARCHIVE_SIGNAL):
            with self.subTest(signal=weak), patch(
                    "grossesondes_institutional_edition.candidate_links",
                    return_value=[{
                        "candidate_url": url, "title": title, "signal": weak
                    }]):
                visited = []
                def read(u):
                    visited.append(u)
                    return index if u == INDEX else detail
                self.assertIsNone(independently_fetch(
                    proposed, TODAY, fetch=read))
                self.assertEqual(visited, [INDEX, url])

    def test_rolling_year_gate_requires_explicit_current_or_two_future_years(self):
        for today, year, expected in (
            ("2026-11-20", 2026, True),
            ("2026-11-20", 2027, True),
            ("2026-11-20", 2028, True),
            ("2026-11-20", 2029, False),
            ("2027-11-20", 2026, False),
            ("2027-11-20", 2029, True),
            ("2028-11-20", 2029, True),
            ("2030-01-01", 2029, False),
        ):
            with self.subTest(today=today, year=year):
                title = "Festival Metal des Garrigues " + str(year)
                row = trusted_source(
                    INDEX, INDEX, DETAIL, title, today)
                self.assertEqual(row is not None, expected)
                if row is not None:
                    self.assertEqual(row["year"], year)
        # Any year outside current +2 is refused BEFORE network access.
        self.assertIsNone(trusted_source(
            INDEX, INDEX, "https://evil.example/2029",
            "Festival Metal des Garrigues 2029", "2027-11-20"))
        self.assertIsNone(trusted_source(
            INDEX, INDEX, DETAIL,
            "Festival Metal des Garrigues 2029", "2026-11-20"))

    def test_genre_missing_from_index_must_be_reproved_from_official_detail(self):
        from regional_festival_discovery import candidate_links
        title = "Festival des Rivages 2027"
        detail = "https://agenda.montpellier.fr/evenement/festival-des-rivages-2027"
        index_html = '<main><a href="' + detail + '">' + title + '</a></main>'
        detail_html = (
            "<main><h1>Festival des Rivages 2027</h1>"
            "<p>Les 4 et 5 juin 2027, un festival de métal et punk.</p></main>"
        )
        self.assertEqual(candidate_links(index_html, INDEX, TODAY), [])
        self.assertTrue(independent_institutional_music_genre(
            detail_html, title, 2027))
        self.assertTrue(independent_institutional_music_genre(
            '<h1><span>Festival des Rivages 2027</span></h1>'
            '<p>Festival de rock et de punk.</p>',
            title, 2027))
        spec = trusted_source(INDEX, INDEX, detail, title, TODAY)
        self.assertIsNotNone(spec)
        p = private_proposal(spec, ("2027-06-04", "2027-06-05"), TODAY)
        self.assertIsNotNone(p)
        visits = []
        def fetch(url):
            visits.append(url)
            return {INDEX: index_html, detail: detail_html}[url]
        fetched = independently_fetch(p, TODAY, fetch=fetch)
        self.assertEqual(fetched, detail_html)
        self.assertEqual(visits, [INDEX, detail])
        self.assertIsNotNone(validate_independent(p, fetched, TODAY))
        signed = collect_registered_institutional_sources(
            {"additions": [p]}, set(), TODAY, fetcher=fetch)
        self.assertTrue(signed["registered-institutional-verified:"+p["slug"]])
        cal, hist, patch = fixtures()
        patch["additions"] = [p]
        patch["updates"] = []
        snapshot = {"festivals.json": cal, "festival-history.json": hist}
        candidate, report = build_candidate(
            snapshot, snapshot, patch, signed, TODAY, trusted_published=True)
        self.assertIn(p["slug"], report["accepted_additions"])
        row = next(x for x in candidate["festivals"] if x["slug"] == p["slug"])
        self.assertEqual(row["startDate"], "2027-06-04")
        self.assertEqual(row["endDate"], "2027-06-05")
        self.assertFalse(row["showOnMap"])
        self.assertIsNone(row["city"])
        self.assertIsNone(row["lat"])
        self.assertEqual(row["lineup"], [])
        self.assertEqual(row["bands"], 0)

    def test_official_detail_theme_gate_rejects_electronic_hidden_wrong_name_and_tours(self):
        title = "Festival des Rivages 2027"
        detail = "https://agenda.montpellier.fr/evenement/festival-des-rivages-2027"
        index_html = '<main><a href="' + detail + '">' + title + '</a></main>'
        spec = trusted_source(INDEX, INDEX, detail, title, TODAY)
        p = private_proposal(spec, ("2027-06-04", "2027-06-05"), TODAY)
        cases = (
            "<main><h1>Festival des Rivages 2027</h1><p>Hardcore techno et rave.</p>"
            "<p>4 et 5 juin 2027.</p></main>",
            "<main><h1>Festival des Rivages 2027</h1>"
            "<p>Festival de hardcore techno les 4 et 5 juin 2027.</p></main>",
            '<main><h1>Festival des Rivages 2027</h1>'
            '<p hidden>Un festival de metal.</p><p>4 et 5 juin 2027.</p></main>',
            '<main><h1>Autre Festival 2027</h1><p>Festival de metal.</p>'
            '<p>Site officiel du Festival des Rivages 2027.</p></main>',
            '<main><h1 hidden>Festival des Rivages 2027</h1>'
            '<h1>Autre Festival 2027</h1><p>Festival de metal</p>'
            '<p>Site officiel du Festival des Rivages 2027</p></main>',
            '<main><h1>Festival des Rivages 2027</h1>'
            '<p>Dates à venir pour le festival.</p>'
            '<h2>Autre Festival 2027</h2>'
            '<p>Festival de metal.</p></main>',
            '<main><h1>Autre Festival 2027</h1><p>Festival de metal'
            ' les 4 et 5 juin 2027.</p></main>',
            '<main><h1>Festival des Rivages 2027</h1>'
            '<script>Festival de metal</script>'
            '<p>4 et 5 juin 2027.</p></main>',
            '<main><h1>Festival des Rivages 2027</h1>'
            '<p>Festival de rock, tournée itinérante de 15 concerts.'
            ' Les 4 et 5 juin 2027.</p></main>',
            '<main><h1>Festival des Rivages 2027</h1>'
            '<p>Festival de metal, annoncé puis annulé.'
            ' Les 4 et 5 juin 2027.</p></main>',
        )
        for html in cases:
            with self.subTest(html=html[:90]):
                self.assertFalse(independent_institutional_music_genre(
                    html, title, 2027))
                seen = []
                self.assertIsNone(independently_fetch(
                    p, TODAY, fetch=lambda url: seen.append(url) or
                    (index_html if url == INDEX else html)))
                self.assertEqual(seen, [INDEX, detail])
                source = collect_registered_institutional_sources(
                    {"additions": [p]}, set(), TODAY,
                    fetcher=lambda url: index_html if url == INDEX else html)
                self.assertFalse(source)

    def test_generic_edition_enters_catalogue_only_after_independent_live_reproof(self):
        p = proposed()
        self.assertIsNotNone(p)
        self.assertEqual(p["proofMode"], PROOF_MODE)
        self.assertEqual(p["evidence"], [INDEX, INDEX, DETAIL])
        self.assertEqual(p["originSlug"], INDEX)
        self.assertIsNone(p["lat"])
        visited = []
        def fetch(url):
            visited.append(url)
            return {INDEX: INDEX_HTML, DETAIL: DETAIL_HTML}[url]
        sources = collect_registered_institutional_sources(
            {"additions":[p]}, set(), TODAY, fetcher=fetch)
        self.assertEqual(visited, [INDEX, DETAIL])
        self.assertTrue(sources["registered-institutional-verified:"+p["slug"]])
        cal, hist, patch = fixtures()
        patch["additions"] = [p]
        patch["updates"] = []
        snapshot = {"festivals.json": cal, "festival-history.json": hist}
        candidate, report = build_candidate(
            snapshot, snapshot, patch, sources, TODAY, trusted_published=True)
        self.assertEqual(report["accepted_additions"], [p["slug"]])
        self.assertEqual(len(candidate["festivals"]), len(cal["festivals"])+1)
        row = candidate["festivals"][-1]
        self.assertEqual(row["startDate"], "2027-06-04")
        self.assertEqual(row["endDate"], "2027-06-05")
        self.assertIsNone(row["city"])
        self.assertIsNone(row["lat"])
        self.assertFalse(row["showOnMap"])
        self.assertEqual(row["lineup"], [])
        self.assertEqual(row["bands"], 0)
        self.assertNotIn("proofMode", row)
        self.assertIn("institutionnel", row["sourceConfidence"])
        missing, held = build_candidate(
            snapshot, snapshot, patch, {}, TODAY, trusted_published=True)
        self.assertEqual(held["accepted_additions"], [])
        self.assertEqual(missing["festivals"], cal["festivals"])
        # Publishing the same source next time must be idempotent.
        again, second = build_candidate(
            snapshot, {"festivals.json": candidate, "festival-history.json": hist},
            patch, {}, TODAY, trusted_published=True)
        self.assertEqual(second["accepted_additions"], [])
        self.assertFalse(second["changed"])

    def test_spoofed_private_urls_are_never_fetched(self):
        p = proposed()
        for altered in (
                dict(p, originSlug="https://evil.example/"),
                dict(p, officialSite="https://evil.example/event"),
                dict(p, source="https://evil.example/event"),
                dict(p, evidence=[INDEX, INDEX, "https://evil.example/"]),
                dict(p, evidence=[INDEX, "https://agenda.montpellier.fr/admin", DETAIL]),
                dict(p, evidence=[INDEX, INDEX, "http://agenda.montpellier.fr/fest"]),
                dict(p, slug="different-metal-fest-2027"),
                dict(p, showOnMap=True),
                dict(p, lineup=["Imaginary Band"], bands=1),
                dict(p, lat=43.1), dict(p, venue="Old Venue"),
                dict(p, extra_field="untrusted")):
            with self.subTest(altered=altered):
                self.assertIsNone(validate_private_proposal(altered, TODAY))
                visited = []
                sources = collect_registered_institutional_sources(
                    {"additions":[altered]}, set(), TODAY,
                    fetcher=lambda url: visited.append(url))
                self.assertEqual(visited, [])
                self.assertFalse(sources)

    def test_missing_live_index_link_or_genre_refuses_before_detail_fetch(self):
        p = proposed()
        for html in (
            "<main>Festival Metal des Garrigues 2027</main>",
            '<a href="https://evil.example/evil">Festival Metal des Garrigues 2027</a>',
            INDEX_HTML.replace("2027</a>", "2028</a>"),
            INDEX_HTML.replace("Festival Metal", "Festival Jazz"),
            INDEX_HTML.replace("Festival Metal", "Concert Metal"),
        ):
            with self.subTest(html=html):
                visited = []
                def fetch(url):
                    visited.append(url)
                    if url == INDEX:
                        return html
                    raise AssertionError("Detail must not be visited")
                self.assertIsNone(independently_fetch(p, TODAY, fetch=fetch))
                self.assertEqual(visited, [INDEX])

    def test_contradictory_dates_hidden_or_cancelled_not_publishable(self):
        p = proposed()
        for html in (
            DETAIL_HTML.replace("4 et 5", "4 et 6"),
            DETAIL_HTML.replace("2027", "2028"),
            DETAIL_HTML.replace("festival de métal", "festival annulé de métal"),
            '<script>Festival Metal des Garrigues 2027, 4 et 5 juin 2027</script>',
            DETAIL_HTML + '<script type="application/ld+json">' +
            '{"@context":"https://schema.org","@type":"MusicEvent",'
            '"name":"Festival Metal des Garrigues 2027",'
            '"startDate":"2027-06-04","endDate":"2027-06-06"}</script>',
        ):
            with self.subTest(html=html):
                self.assertIsNone(validate_independent(p,html,TODAY))
                sources = collect_registered_institutional_sources(
                    {"additions":[p]}, set(), TODAY,
                    fetcher=lambda url: INDEX_HTML if url == INDEX else html)
                self.assertFalse(sources)

    def test_different_slug_same_official_page_and_year_is_duplicate(self):
        p=proposed()
        cal, hist, patch=fixtures()
        other = {"slug":"same-event-other-title-2027",
                 "name":"Another Festival 2027","startDate":"2027-06-04",
                 "officialSite":DETAIL}
        self.assertTrue(conflicts_with_signed_catalogue(
            p,cal["festivals"]+[other],hist["knownFestivals"]))
        self.assertFalse(conflicts_with_signed_catalogue(
            p,cal["festivals"],hist["knownFestivals"]))

    def test_four_pending_institutions_rotate_two_per_day(self):
        proposals = []
        anchors = []
        details = {}
        for name in ("Nord", "Sud", "Est", "Ouest"):
            title = "Festival Metal des " + name + " 2027"
            url = INDEX + "evenement/festival-metal-des-" + name.lower() + "-2027"
            proposal = private_proposal({
                "index_url":INDEX, "index_page":INDEX,
                "url":url, "title":title, "year":2027,
            }, ("2027-06-04","2027-06-05"), TODAY)
            self.assertIsNotNone(proposal)
            proposals.append(proposal)
            anchors.append('<a href="' + url + '">' + title + '</a>')
            details[url] = ('<h1>' + title + '</h1>'
                            '<p>4 et 5 juin 2027, festival de metal</p>')
        index_html = "<main>" + "".join(anchors) + "</main>"
        def run_day(day):
            checked = []
            def fetch(url):
                checked.append(url)
                return index_html if url == INDEX else details[url]
            sources=collect_registered_institutional_sources(
                {"additions":proposals}, set(), day, fetcher=fetch)
            return set(k for k in sources if
                       k.startswith("registered-institutional-verified:")), checked
        first, visits1 = run_day(TODAY)
        second, visits2 = run_day("2026-11-08")
        self.assertEqual(len(first),2)
        self.assertEqual(len(second),2)
        self.assertEqual(len(first|second),4)
        self.assertEqual(len(visits1),4)
        self.assertEqual(len(visits2),4)

    def test_publisher_recheck_skips_already_published_slug(self):
        p=proposed()
        visited=[]
        sources = collect_registered_institutional_sources(
            {"additions":[p]}, {p["slug"]}, TODAY,
            fetcher=lambda u: visited.append(u))
        self.assertEqual(visited,[])
        self.assertEqual(sources,{})


if __name__=="__main__":
    unittest.main()
