"""Offline contracts for isolated signed-origin browser evidence."""
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "festival-automation"))

from grossesondes_browser_readonly_collect import (
    signed_targets, prioritize_unavailable, collect, SCHEMA,
)
from grossesondes_cloud_sync import load_isolated_browser_evidence

HOME = "https://www.mozhell.fr/fr/"
OTHER = "https://festivalgueulesdebois.com/"
HTML = "<main><h1>MozHell Open Air 2027</h1><p>23 au 25 juillet 2027</p></main>"
DAY = "2026-11-24"

def fixtures():
    published = {"schema": 1, "festivals": [
        {"slug": "mozhell-open-air-2027", "officialSite": HOME,
         "startDate": "2027-07-23", "lat": None, "lon": None,
         "showOnMap": False},
        {"slug": "located-2027", "officialSite": OTHER,
         "startDate": "2027-08-19", "lat": 47.0, "lon": 2.0,
         "showOnMap": True},
    ]}
    history = {"schema": 2, "knownFestivals": [
        {"slug": "old-open-air", "officialSite": OTHER, "lastKnownYear": 2026}
    ]}
    return published, history

class IsolatedBrowserCollectionTests(unittest.TestCase):
    def test_only_registered_public_origins_selected(self):
        pub, hist = fixtures()
        sources = signed_targets(pub, hist, date(2026, 11, 24), slot=0)
        self.assertEqual(set(sources), {HOME, OTHER})
        self.assertNotIn("https://evil.example/path", sources)

    def test_already_located_future_editions_also_receive_browser_slots(self):
        pub, hist = fixtures()
        pub["festivals"][0]["lat"] = 46.1
        pub["festivals"][0]["lon"] = 6.1
        pub["festivals"][0]["showOnMap"] = True
        sources = signed_targets(pub, hist, date(2026, 11, 24), slot=1)
        self.assertIn(HOME, sources)
        self.assertIn(OTHER, sources)

    def test_undated_but_officially_announced_future_edition_not_ignored(self):
        pub, hist = fixtures()
        pub["festivals"][0]["startDate"] = None
        sources = signed_targets(pub, hist, date(2026, 11, 24), slot=2)
        self.assertIn(HOME, sources)

    def test_expired_2026_editions_never_exhaust_browser_slots(self):
        pub, hist = fixtures()
        pub["festivals"].append({
            "slug": "expired-festival-2026",
            "officialSite": "https://expired-festival.example/",
            "startDate": "2026-10-04", "lat": None, "lon": None,
            "showOnMap": False})
        targets = signed_targets(pub, hist, date(2026, 11, 24), slot=0)
        self.assertNotIn("https://expired-festival.example/", targets)
        self.assertIn(HOME, targets)

    def test_actual_https_failures_receive_browser_slots_outside_baseline(self):
        pub, hist = fixtures()
        pub["festivals"] = [
            {"slug": f"festival-{i}-2027",
             "name": f"Festival Exemple {i} 2027",
             "officialSite": f"https://festival-exemple-{i}.fr/",
             "startDate": "2027-08-19", "lat": 47.0, "lon": 2.0,
             "showOnMap": True}
            for i in range(14)]
        baseline = signed_targets(pub, hist, date.fromisoformat(DAY), slot=0)
        failed = next(r["officialSite"] for r in pub["festivals"]
                      if r["officialSite"] not in baseline)
        def fetch(url):
            if url == failed:
                raise OSError("HTTP unavailable")
            return HTML
        targets, probed, unavailable = prioritize_unavailable(
            pub, hist, date.fromisoformat(DAY), 0, event_name="push", fetch=fetch)
        self.assertEqual(probed, 14)
        self.assertEqual(unavailable, 1)
        self.assertEqual(targets[0], failed)
        self.assertIn(OTHER, targets)
        self.assertLessEqual(len(targets), 8)
        self.assertEqual(len(targets), len(set(targets)))

    def test_incomplete_linkless_root_can_receive_browser_slot(self):
        pub, hist = fixtures()
        pub["festivals"] = [
            {"slug": f"festival-{i}-2027",
             "officialSite": f"https://festival-exemple-{i}.fr/",
             "startDate": "2027-08-19", "lat": 47.0, "lon": 2.0,
             "showOnMap": True, "bands": 5}
            for i in range(14)]
        baseline = signed_targets(pub, hist, date.fromisoformat(DAY), slot=0)
        candidate = next(row for row in pub["festivals"]
                         if row["officialSite"] not in baseline)
        candidate["bands"] = None
        target = candidate["officialSite"]
        def fetch(url):
            return "<main>Loading</main>" if url == target else (
                '<main><a href="/programmation/">Programme</a></main>')
        targets, probed, unavailable = prioritize_unavailable(
            pub, hist, date.fromisoformat(DAY), 0, event_name="push", fetch=fetch)
        self.assertEqual((probed, unavailable), (14, 0))
        self.assertEqual(targets[0], target)
        self.assertIn(OTHER, targets)
        self.assertLessEqual(len(targets), 8)
        candidate["bands"] = 0
        candidate["lineup"] = []
        zero_targets, _, _ = prioritize_unavailable(
            pub, hist, date.fromisoformat(DAY), 0, event_name="push", fetch=fetch)
        self.assertEqual(zero_targets, targets)
        candidate["lineup"] = ["Known Artist"]
        known_targets, _, _ = prioritize_unavailable(
            pub, hist, date.fromisoformat(DAY), 0, event_name="push", fetch=fetch)
        self.assertEqual(known_targets, baseline)

    def test_undated_located_shell_gets_periodic_browser_priority(self):
        pub, hist = fixtures()
        pub["festivals"] = [
            {"slug": f"festival-{i}-2027",
             "name": f"Festival Exemple {i} 2027",
             "officialSite": f"https://festival-exemple-{i}.fr/",
             "startDate": "2027-08-19", "endDate": "2027-08-20",
             "lat": 47.0, "lon": 2.0, "showOnMap": True, "bands": 5}
            for i in range(14)]
        baseline = signed_targets(pub, hist, date.fromisoformat(DAY), slot=1)
        candidate = next(row for row in pub["festivals"]
                         if row["officialSite"] not in baseline)
        candidate.update(status="Dates à venir", startDate=None, endDate=None)
        target = candidate["officialSite"]
        targets, probed, unavailable = prioritize_unavailable(
            pub, hist, date.fromisoformat(DAY), 1, event_name="push",
            fetch=lambda _: '<main><a href="/programmation/">Programme</a></main>')
        self.assertEqual((probed, unavailable), (14, 0))
        self.assertEqual(targets[0], target)
        self.assertIn(OTHER, targets)
        self.assertLessEqual(len(targets), 8)
        self.assertEqual(len(targets), len(set(targets)))
        targets, _, _ = prioritize_unavailable(
            pub, hist, date.fromisoformat(DAY), 1, event_name="push",
            fetch=lambda _: '<main><a href="https://www.billetweb.fr/example">Billetterie</a></main>')
        self.assertEqual(targets, signed_targets(pub, hist, date.fromisoformat(DAY), 1))

    def test_signed_ticket_context_reject_gets_bounded_rendered_review(self):
        pub, hist = fixtures()
        pub["festivals"] = [
            {"slug": f"festival-{i:02d}-2027",
             "name": f"Festival Exemple {i} 2027",
             "officialSite": f"https://festival-exemple-{i:02d}.fr/",
             "startDate": "2027-08-19", "endDate": "2027-08-20",
             "lat": None, "lon": None, "showOnMap": False}
            for i in range(14)]
        baseline = signed_targets(pub, hist, date.fromisoformat(DAY), slot=0)
        row = next(r for r in pub["festivals"] if r["officialSite"] not in baseline)
        target = row["officialSite"]
        vendor = "https://www.billetweb.fr/festival-exemple-2027-8"
        button = ('<button role="link" type="button" onclick="'
                  "x5engine.utils.location('" + vendor + "');"
                  '">RESERVER</button>')
        raw = '<main><div hidden>' + button + '</div></main>'
        def fetch(url):
            return raw if url == target else HTML
        selected, probed, unavailable = prioritize_unavailable(
            pub, hist, date.fromisoformat(DAY), 0, event_name="push", fetch=fetch)
        self.assertEqual((probed, unavailable), (14, 0))
        self.assertEqual(selected[0], target)
        self.assertLessEqual(len(selected), 8)
        self.assertIn(OTHER, selected)
        self.assertEqual(len(selected), len(set(selected)))
        # Only the already signed root is rendered; no vendor navigation.
        calls, diagnostics = [], []
        def render(url):
            calls.append(url)
            return '<main>' + button + '</main>'
        report = collect([target], renderer=render, diagnostics=diagnostics)
        self.assertEqual(calls, [target])
        self.assertEqual(diagnostics[0]["literal_reservation_button_review"]["accepted_targets"], 1)
        self.assertNotIn(vendor, str(diagnostics))
        self.assertEqual(len(report["entries"]), 1)
        # A still-hidden DOM must remain refused.
        diagnostics = []
        collect([target], renderer=lambda _: raw, diagnostics=diagnostics)
        self.assertEqual(diagnostics[0]["literal_reservation_button_review"]["accepted_targets"], 0)
        # Already located editions do not receive this new priority.
        row.update(lat=47.0, lon=2.0, showOnMap=True)
        selected, _, _ = prioritize_unavailable(
            pub, hist, date.fromisoformat(DAY), 0, event_name="push", fetch=fetch)
        self.assertEqual(selected, signed_targets(pub, hist, date.fromisoformat(DAY), 0))

    def test_no_https_failure_preserves_original_rotation(self):
        pub, hist = fixtures()
        targets, probed, unavailable = prioritize_unavailable(
            pub, hist, date.fromisoformat(DAY), 1, fetch=lambda url: HTML)
        self.assertEqual(targets, signed_targets(pub, hist, date.fromisoformat(DAY), 1))
        self.assertEqual(probed, 2)
        self.assertEqual(unavailable, 0)

    def test_failure_priority_remains_bounded_and_rotates(self):
        pub, hist = fixtures()
        pub["festivals"] = [
            {"slug": f"festival-{i}-2027",
             "name": f"Festival Exemple {i} 2027",
             "officialSite": f"https://festival-exemple-{i}.fr/",
             "startDate": "2027-08-19", "lat": None, "lon": None,
             "showOnMap": False}
            for i in range(10)]
        def fetch(url):
            raise OSError("HTTP unavailable")
        first, probed, unavailable = prioritize_unavailable(
            pub, hist, date.fromisoformat(DAY), 0, fetch=fetch)
        second, _, _ = prioritize_unavailable(
            pub, hist, date.fromisoformat(DAY), 1, fetch=fetch)
        self.assertEqual(probed, 10)
        self.assertEqual(unavailable, 10)
        self.assertFalse(set(first[:5]) & set(second[:5]))
        self.assertIn(OTHER, first)
        self.assertIn(OTHER, second)
        self.assertLessEqual(len(first), 8)
        self.assertLessEqual(len(second), 8)

    def test_failed_unlocated_roots_get_priority_without_starving_other_roots(self):
        pub, hist = fixtures()
        pub["festivals"] = [
            {"slug": f"festival-{i:02d}-2027",
             "name": f"Festival Exemple {i} 2027",
             "officialSite": f"https://festival-exemple-{i:02d}.fr/",
             "startDate": "2027-08-19",
             "lat": None if i < 6 else 47.0,
             "lon": None if i < 6 else 2.0,
             "showOnMap": i >= 6}
            for i in range(12)]
        missing = {row["officialSite"] for row in pub["festivals"][:6]}
        located = {row["officialSite"] for row in pub["festivals"][6:]}
        def fetch(url):
            raise OSError("HTTP unavailable")
        seen = set()
        for slot in range(3):
            targets, probed, unavailable = prioritize_unavailable(
                pub, hist, date.fromisoformat(DAY), slot,
                event_name="push", fetch=fetch)
            self.assertEqual((probed, unavailable), (12, 12))
            self.assertEqual(len(set(targets[:5]) & missing), 3)
            self.assertEqual(len(set(targets[:5]) & located), 2)
            self.assertEqual(len(targets), len(set(targets)))
            self.assertLessEqual(len(targets), 8)
            self.assertIn(OTHER, targets)
            seen.update(targets[:5])
        self.assertEqual(seen, missing | located)

    def test_repeated_runs_same_half_day_advance_failure_rotation(self):
        pub, hist = fixtures()
        pub["festivals"] = [
            {"slug": f"festival-{i:02d}-2027",
             "officialSite": f"https://festival-exemple-{i:02d}.fr/",
             "startDate": "2027-08-19", "lat": None, "lon": None,
             "showOnMap": False}
            for i in range(10)]
        def fetch(url):
            raise OSError("HTTP unavailable")
        first, probed, unavailable = prioritize_unavailable(
            pub, hist, date.fromisoformat(DAY), 0, event_name="push",
            fetch=fetch, rotation_tick=100)
        second, _, _ = prioritize_unavailable(
            pub, hist, date.fromisoformat(DAY), 0, event_name="push",
            fetch=fetch, rotation_tick=101)
        self.assertEqual((probed, unavailable), (10, 10))
        self.assertFalse(set(first[:5]) & set(second[:5]))
        self.assertIn(OTHER, first)
        self.assertIn(OTHER, second)
        self.assertLessEqual(len(first), 8)
        self.assertLessEqual(len(second), 8)

    def test_oversized_missing_rosters_rotate_without_expanding_failure_quota(self):
        from dns_pinned_https import OfficialHTMLSizeError
        pub, hist = fixtures()
        pub["festivals"] = [
            {"slug": f"festival-{i:02d}-2027",
             "name": f"Festival Exemple {i} 2027",
             "officialSite": f"https://festival-exemple-{i:02d}.fr/",
             "startDate": "2027-08-19", "endDate": "2027-08-20",
             "lat": None if i < 6 else 47.0,
             "lon": None if i < 6 else 2.0,
             "showOnMap": i >= 6, "bands": None}
            for i in range(12)]
        missing = {row["officialSite"] for row in pub["festivals"][:6]}
        located = {row["officialSite"] for row in pub["festivals"][6:]}
        oversized = {pub["festivals"][5]["officialSite"],
                     pub["festivals"][11]["officialSite"]}
        def fetch(url):
            if url in oversized:
                raise OfficialHTMLSizeError("bounded root")
            raise OSError("HTTP unavailable")
        ordinary_seen = set()
        for rotation in range(12):
            targets, probed, unavailable = prioritize_unavailable(
                pub, hist, date.fromisoformat(DAY), 0, event_name="push",
                fetch=fetch, rotation_tick=rotation)
            self.assertEqual((probed, unavailable), (12, 12))
            self.assertEqual(len(targets), len(set(targets)))
            self.assertLessEqual(len(targets), 8)
            self.assertIn(OTHER, targets)
            self.assertEqual(len(set(targets[:5]) & missing), 3)
            self.assertEqual(len(set(targets[:5]) & located), 2)
            if rotation % 2:
                self.assertTrue(oversized <= set(targets[:5]))
            else:
                ordinary_seen.update(targets[:5])
        self.assertEqual(ordinary_seen, missing | located)
        # A roster already published must not gain the new priority.
        for row in pub["festivals"]:
            row["bands"] = 4
        targets, _, _ = prioritize_unavailable(
            pub, hist, date.fromisoformat(DAY), 0, event_name="push",
            fetch=fetch, rotation_tick=1)
        self.assertEqual(targets[:3], sorted(missing)[3:])
        self.assertEqual(targets[3:5], sorted(located)[2:4])

    def test_browser_diagnostics_only_fixed_categories_and_signed_roots(self):
        from grossesondes_official_browser_probe import BrowserEvidenceError
        diagnostics = []
        def render(url):
            if url == OTHER:
                raise BrowserEvidenceError("invalid_bounded_dom")
            return HTML
        report = collect([HOME, OTHER], renderer=render, diagnostics=diagnostics)
        self.assertEqual(diagnostics, [
            {"url": HOME, "status": "root_rendered", "bytes": len(HTML.encode()),
             "markup_anchors": 0, "markup_programme_anchors": 0,
             "parsed_anchors": 0, "parsed_programme_anchors": 0,
             "selected_links": 0, "selected_programme_links": 0},
            {"url": OTHER, "status": "invalid_bounded_dom"}])
        self.assertNotIn("diagnostics", report)
        diagnostics = []
        def secret_failure(url):
            raise OSError("DO_NOT_LOG_PRIVATE_EXCEPTION")
        collect([HOME], renderer=secret_failure, diagnostics=diagnostics)
        self.assertEqual(diagnostics, [{"url": HOME, "status": "network_error"}])
        self.assertNotIn("DO_NOT_LOG", str(diagnostics))
        self.assertEqual(BrowserEvidenceError("private message").reason, "navigation_failed")

    def test_failed_network_does_not_serialize_exception_or_html(self):
        urls = [HOME, OTHER]
        def render(url):
            if url == OTHER:
                raise OSError("CREDENTIALS_SHOULD_NOT_LEAK")
            return HTML
        report = collect(urls, renderer=render)
        self.assertEqual(len(report["entries"]), 1)
        self.assertEqual(report["entries"][0]["officialSite"], HOME)
        self.assertNotIn("CREDENTIALS_SHOULD_NOT_LEAK", str(report))
        self.assertEqual(report["entries"][0]["sha256"],
                         sha256(HTML.encode()).hexdigest())

    def test_follows_bounded_same_host_official_ticket_link(self):
        linked = "https://www.mozhell.fr/fr/billetterie"
        home = '<main><a href="/fr/billetterie">Billetterie officielle</a></main>'
        called = []
        def render(url):
            called.append(url)
            return home if url == HOME else HTML
        proof = collect([HOME], renderer=render)
        self.assertEqual(called, [HOME, linked])
        self.assertEqual(len(proof["entries"]), 2)

    def test_link_diagnostics_are_bounded_and_do_not_disclose_discovered_urls(self):
        from grossesondes_official_browser_probe import BrowserEvidenceError
        home = ('<main><a href="/fr/lineup">Programmation</a>'
                '<a href="/fr/billetterie">Billetterie</a></main>')
        diagnostics = []
        def render(url):
            if url == HOME:
                return home
            if url.endswith("/lineup"):
                raise BrowserEvidenceError("invalid_bounded_dom")
            return HTML
        report = collect([HOME], renderer=render, diagnostics=diagnostics)
        self.assertEqual(len(report["entries"]), 2)
        self.assertEqual(diagnostics[1:], [
            {"url": HOME, "link_slot": 1, "role": "programme",
             "status": "invalid_bounded_dom"},
            {"url": HOME, "link_slot": 2, "role": "other",
             "status": "link_rendered", "bytes": len(HTML.encode())}])
        self.assertNotIn("/lineup", str(diagnostics))
        self.assertNotIn("/billetterie", str(diagnostics))

    def test_linkless_root_diagnostic_counts_hidden_programme_without_admitting_it(self):
        diagnostics = []
        html = ('<main><div hidden><a href="/private/lineup">Old programme</a></div>'
                '<a href="/shop">Shop</a></main>')
        result = collect([HOME], renderer=lambda _: html, diagnostics=diagnostics)
        self.assertEqual(len(result["entries"]), 1)
        self.assertEqual(diagnostics[0]["markup_programme_anchors"], 1)
        self.assertEqual(diagnostics[0]["parsed_programme_anchors"], 0)
        self.assertEqual(diagnostics[0]["selected_links"], 0)
        self.assertNotIn("/private/", str(diagnostics))

    def test_browser_stops_following_origin_links_after_http_429(self):
        from grossesondes_official_browser_probe import BrowserEvidenceError
        home = ('<main><a href="/fr/lineup">Programmation</a>'
                '<a href="/fr/billetterie">Billetterie</a></main>')
        called = []
        diagnostics = []
        def render(url):
            called.append(url)
            if url == HOME:
                return home
            if url == OTHER:
                return HTML
            raise BrowserEvidenceError("http_429")
        result = collect([HOME, OTHER], renderer=render, diagnostics=diagnostics)
        self.assertEqual(called, [HOME, "https://www.mozhell.fr/fr/lineup", OTHER])
        self.assertEqual(len(result["entries"]), 2)
        self.assertEqual(diagnostics[1]["status"], "http_429")

    def test_reject_unsafe_unsigned_url(self):
        with self.assertRaises(ValueError):
            collect(["http://localhost/"], renderer=lambda _: HTML)

class IsolatedBrowserArtifactTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "evidence.json"
        self.pub, self.history = fixtures()
        self.payload = {"schema": SCHEMA, "date": DAY,
                        "entries": [{"officialSite": HOME, "html": HTML,
                        "sha256": sha256(HTML.encode()).hexdigest()}]}

    def read(self):
        self.path.write_text(json.dumps(self.payload), encoding="utf-8")
        return load_isolated_browser_evidence(
            self.path, self.pub, self.history, DAY)

    def test_same_run_signed_html_verified_by_digest(self):
        self.assertEqual(self.read(), {HOME: HTML})

    def test_tampered_html_cannot_enter_publisher(self):
        self.payload["entries"][0]["html"] = HTML + " <script>fake</script>"
        with self.assertRaises(ValueError):
            self.read()

    def test_unknown_source_cannot_enter_publisher(self):
        self.payload["entries"][0]["officialSite"] = "https://other.example/"
        with self.assertRaises(ValueError):
            self.read()

    def test_cross_day_artifact_cannot_enter_publisher(self):
        self.payload["date"] = "2026-11-23"
        with self.assertRaises(ValueError):
            self.read()

    def test_large_rendered_dom_preserves_link_provenance_but_raw_limit_stays(self):
        from grossesondes_existing_official_updates import page, linked_pages
        link = "https://www.mozhell.fr/fr/billetterie"
        homepage = ('<script>' + 'x' * 700_000 + '</script>'
                    '<main><a href="/fr/billetterie">Billetterie</a></main>')
        with self.assertRaises(ValueError):
            page(homepage)
        with self.assertRaises(ValueError):
            page("é" * 710_000, rendered=True)
        self.assertEqual(linked_pages(HOME, page(homepage, rendered=True)), [link])
        collected = collect([HOME], renderer=lambda url: homepage if url == HOME else HTML)
        self.assertEqual([x["officialSite"] for x in collected["entries"]], [HOME, link])
        self.payload["entries"] = collected["entries"]
        self.assertEqual(self.read()[link], HTML)

    def test_signed_home_link_may_enter_only_if_actually_discovered(self):
        link = "https://www.mozhell.fr/fr/billetterie"
        homepage = '<main><a href="/fr/billetterie">Billetterie</a></main>'
        self.payload["entries"][0]["html"] = homepage
        self.payload["entries"][0]["sha256"] = sha256(homepage.encode()).hexdigest()
        self.payload["entries"].append({
            "officialSite": link, "html": HTML,
            "sha256": sha256(HTML.encode()).hexdigest()})
        self.assertEqual(self.read()[link], HTML)
        self.payload["entries"][0]["html"] = "<main>aucun lien</main>"
        self.payload["entries"][0]["sha256"] = sha256(
            self.payload["entries"][0]["html"].encode()).hexdigest()
        with self.assertRaises(ValueError):
            self.read()

    def test_linkless_root_historical_navigation_is_bounded_and_revalidated(self):
        from dns_pinned_https import OfficialHTTPStatusError
        from grossesondes_official_browser_probe import BrowserEvidenceError
        self.payload["date"] = "2026-11-29"
        today = self.payload["date"]
        tick = date.fromisoformat(today).toordinal() * 2 + 1
        self.assertEqual(tick % 4, 3)
        audit = "https://www.mozhell.fr/fr/infos"
        route = "https://www.mozhell.fr/fr/lineup"
        self.pub["festivals"][0].update(
            endDate="2027-07-25", bands=None, auditSources=[HOME, audit])
        root = "<main>Loading</main>"
        navigation = ('<main><a href="/fr/lineup">Programme</a>'
                      '<a href="https://elsewhere.example/lineup">Other</a></main>')
        calls = []
        def render(url):
            calls.append(("render", url))
            return root if url == HOME else HTML
        def fetch(url):
            calls.append(("raw", url))
            self.assertEqual(url, audit)
            return navigation
        kwargs = dict(published=self.pub, today=today, audit_tick=tick, audit_fetch=fetch)
        proof = collect([HOME], renderer=render, **kwargs)
        self.assertEqual(calls, [("render", HOME), ("raw", audit), ("render", route)])
        self.payload["entries"] = proof["entries"]
        def read():
            self.path.write_text(json.dumps(self.payload), encoding="utf-8")
            return load_isolated_browser_evidence(self.path, self.pub, self.history, today)
        self.assertEqual(read(), {HOME: root, route: HTML})
        # No arbitrary second hop, no hidden or unsigned navigation.
        nav = self.payload["entries"][1]
        saved = dict(nav)
        nav["html"] = '<main><div hidden><a href="/fr/lineup">Programme</a></div></main>'
        nav["sha256"] = sha256(nav["html"].encode()).hexdigest()
        with self.assertRaises(ValueError):
            read()
        nav.update(saved)
        self.pub["festivals"][0]["auditSources"] = [HOME]
        with self.assertRaises(ValueError):
            read()
        self.pub["festivals"][0]["auditSources"] = [HOME, audit]
        self.payload["entries"] = proof["entries"][:2]
        self.assertEqual(read(), {HOME: root})
        # A rate limit on the navigation read never triggers a render.
        calls.clear()
        def limited(url):
            calls.append(("raw", url))
            raise OfficialHTTPStatusError(429)
        kwargs["audit_fetch"] = limited
        diagnostics = []
        stopped = collect([HOME], renderer=render, diagnostics=diagnostics, **kwargs)
        self.assertEqual(calls, [("render", HOME), ("raw", audit)])
        self.assertEqual(len(stopped["entries"]), 1)
        self.assertEqual(diagnostics[-1]["status"], "http_429")
        # Ordinary half-day passes retain the original network budget.
        calls.clear()
        kwargs["audit_tick"] = tick-1
        self.assertEqual(len(collect([HOME], renderer=render, **kwargs)["entries"]), 1)
        self.assertEqual(calls, [("render", HOME)])

    def test_missing_browser_artifact_fails_closed(self):
        self.assertEqual(load_isolated_browser_evidence(
            self.path, self.pub, self.history, DAY), {})

if __name__ == "__main__":
    unittest.main()
