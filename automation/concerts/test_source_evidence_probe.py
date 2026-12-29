"""Unknown-origin HTTPS research: security and independent evidence boundary."""
from __future__ import annotations

import copy
import datetime as dt
import json
import socket
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import source_evidence_probe as probe
import source_admission_intake as intake

TODAY = dt.date(2026, 11, 21)
DETAIL = "https://unknown-venue.fr/agenda/first-metal-show/"
LISTING = "https://unknown-venue.fr/agenda/"


def queue(host="unknown-venue.fr", *, date="2027-03-03", stable=2):
    source_page = "https://" + host + "/agenda/"
    event_url = source_page + "first-metal-show/"
    return {"host": host, "alreadyReviewedAuthority": False,
            "stableOnDistinctDays": stable, "sameHostEventLeads": 1,
            "eventLeads": 1, "examples": [{
                "sourcePage": source_page, "eventUrl": event_url,
                "date": date, "candidateId": "unknown-artist-metal"
            }]}


def report(rows):
    return {"schema": intake.SCHEMA,
            "publicationAllowed": False, "automaticTrustGranted": False,
            "reviewQueue": rows}


def html_event(date="2027-03-03", kind="MusicEvent", url=DETAIL):
    return ('<html><title>New bands</title>'
            '<script type="application/ld+json">'
            + json.dumps({"@type": kind, "name": "Unknown metal band",
                          "url": url, "startDate": date + "T20:00:00+01:00"})
            + '</script></html>')


class SourceProbeTests(unittest.TestCase):

    def test_reviewed_organizer_itinerary_preserves_and_replays_each_stop(self):
        from test_organizer_visible_itinerary import (HTML, BASE, SOURCE, HINTS, DAY, LINKS)
        import organizer_visible_itinerary as itinerary
        rows = itinerary.scan(HTML, BASE, SOURCE, DAY, HINTS)
        self.assertEqual(len(rows), 3)
        for i, candidate in enumerate(rows):
            registry = {"schema": intake.REGISTRY_SCHEMA, "items": {
                candidate["candidateId"]: {"status": "pending_review",
                  "stableObservations": 2, "candidate": candidate}}}
            catalogue = {"schemaVersion": 1, "events": []}
            report = intake.build(registry, catalogue, DAY,
                                  organizer_sources=[], reviewed_venues={})
            example = report["reviewQueue"][0]["examples"][0]
            self.assertEqual(example["ticketUrl"], LINKS[i])
            self.assertEqual(example["artistNamesToVerify"], candidate["artistNamesToVerify"])
            hits = []
            result = probe.build(report, DAY, slot=2,
                                 fetch=lambda url, cache: hits.append(url) or HTML)
            self.assertEqual(hits, [BASE])
            check = result["sourceChecks"][0]
            self.assertTrue(check["matchingVisibleOrganizerItinerary"])
            proof = check["organizerItineraryObservation"]
            self.assertEqual(proof["date"], candidate["date"])
            self.assertEqual(proof["department"], candidate["department"])
            self.assertEqual(proof["ticketUrl"], LINKS[i])
            self.assertEqual(proof["artistNames"], ["Gwydion", "Aktarum", "Razkhaal"])
            self.assertFalse(proof["ticketPageFetched"])
            self.assertFalse(proof["cityVerified"])
            self.assertFalse(proof["venueAddressVerified"])
            self.assertFalse(proof["independentEventVerified"])
            self.assertFalse(proof["publicationAllowed"])
            self.assertFalse(check["exactEventDetailFetched"])
            self.assertFalse(check["matchingStructuredDate"])
            self.assertEqual(check["status"], "needs_independent_official_corroboration")

    def test_itinerary_replay_refuses_changed_stop_bill_ticket_and_cancellation(self):
        from test_organizer_visible_itinerary import (HTML, BASE, SOURCE, HINTS, DAY, LINKS)
        import organizer_visible_itinerary as itinerary
        row = itinerary.scan(HTML, BASE, SOURCE, DAY, HINTS)[1]
        example = dict(row, sourceLabel=itinerary.LABEL, sourcePage=BASE, eventUrl=BASE)
        self.assertIsNotNone(probe.replay_organizer_itinerary(HTML, example, SOURCE, DAY))
        for changed in (
            HTML.replace("05/02/27", "15/02/27"),
            HTML.replace("Le Secret Place (34)", "Le Secret Place (33)"),
            HTML.replace(LINKS[1], LINKS[1] + "-changed"),
            HTML.replace("Aktarum - Razkhaal", "Aktarum - Other Support"),
            HTML.replace("GWYDION (", "Annulé : GWYDION ("),
        ):
            self.assertIsNone(probe.replay_organizer_itinerary(changed, example, SOURCE, DAY))
        self.assertIsNone(probe.replay_organizer_itinerary(
            HTML, dict(example, candidateId="forged"), SOURCE, DAY))
        self.assertNotEqual(probe.example_key(example),
                            probe.example_key(dict(example, ticketUrl=LINKS[0])))

    def test_unreviewed_itinerary_and_unstable_claims_do_not_fetch(self):
        from test_organizer_visible_itinerary import (HTML, BASE, SOURCE, HINTS, DAY)
        import organizer_visible_itinerary as itinerary
        row = itinerary.scan(HTML, BASE, SOURCE, DAY, HINTS)[1]
        registry = {"schema": intake.REGISTRY_SCHEMA, "items": {"one": {
            "status": "pending_review", "stableObservations": 1, "candidate": row}}}
        catalogue = {"schemaVersion": 1, "events": []}
        data = intake.build(registry, catalogue, DAY, organizer_sources=[], reviewed_venues={})
        hits = []
        self.assertEqual(probe.build(data, DAY, slot=2, fetch=lambda u, c: hits.append(u))["checkedHosts"], 0)
        registry["items"]["one"]["stableObservations"] = 2
        forged = dict(row, sourcePage="https://unlisted-tour.fr/",
                      sourceUrl="https://unlisted-tour.fr/")
        registry["items"]["one"]["candidate"] = forged
        data = intake.build(registry, catalogue, DAY, organizer_sources=[], reviewed_venues={})
        result = probe.build(data, DAY, slot=2, fetch=lambda u, c: hits.append(u))
        self.assertFalse(hits)
        self.assertEqual(result["sourceChecks"][0]["status"], "held_unverifiable_source")
        self.assertFalse(result["publicationAllowed"])

    def test_unknown_domains_can_be_examined_without_a_manifest_entry(self):
        hits = []
        def fetch(url, cache):
            hits.append(url)
            return html_event() if url == DETAIL else "<html>Venue programme</html>"
        data = probe.build(report([queue()]), TODAY, slot=2, fetch=fetch)
        self.assertEqual(hits, [LISTING, DETAIL])
        self.assertEqual(data["eligibleUnknownHosts"], 1)
        self.assertEqual(data["checkedHosts"], 1)
        self.assertEqual(data["sourceChecks"][0]["status"],
                         "needs_independent_official_corroboration")
        self.assertTrue(data["sourceChecks"][0]["matchingStructuredDate"])
        self.assertFalse(data["automaticTrustGranted"])
        self.assertFalse(data["independentCorroborationVerified"])
        self.assertFalse(data["publicationAllowed"])

    def test_unknown_tour_organizer_calendar_gets_private_evidence(self):
        row = queue("unlisted-tour.fr", date="2027-02-04", stable=3)
        row["sameHostEventLeads"] = 7
        row["eventLeads"] = 7
        row["examples"][0].update({
            "sourcePage": "https://unlisted-tour.fr/",
            "eventUrl": "https://unlisted-tour.fr/",
            "city": "Saint-Jean-de-Védas (Montpellier)",
            "venue": "Victoire 2, 2 rue Théophraste-Renaudot",
        })
        document = (
            "<html><p>European touring metal 2027, 39 shows.</p><p>"
            "1/20 🇩🇪 Aschaffenburg – Colos-Saal<br/>"
            "2/3 🇫🇷 Grenoble – L’Ilyade<br/>"
            "2/4 🇫🇷 Montpellier – Victoire 2<br/>"
            "2/11 🇫🇷 Toulouse – Le Rex</p></html>")
        reads = []
        result = probe.build(
            report([row]), TODAY, slot=2,
            fetch=lambda url, cache: reads.append(url) or document)
        self.assertEqual(len(reads), 2)
        self.assertEqual(result["checkedHosts"], 1)
        check = result["sourceChecks"][0]
        self.assertTrue(check["matchingVisibleTourDatePlace"])
        self.assertFalse(check["matchingStructuredDate"])
        self.assertEqual(check["status"],
                         "needs_independent_official_corroboration")
        self.assertFalse(check["independentCorroborationVerified"])
        self.assertFalse(check["automaticTrustGranted"])
        self.assertFalse(check["publicationAllowed"])
        self.assertFalse(result["publicationAllowed"])
        # One show is not a reviewed multi-stop tour. No special-case domain.
        row["eventLeads"] = row["sameHostEventLeads"] = 1
        result = probe.build(
            report([row]), TODAY, slot=2,
            fetch=lambda url, cache: document)
        self.assertFalse(
            result["sourceChecks"][0]["matchingVisibleTourDatePlace"])
        self.assertEqual(result["sourceChecks"][0]["status"],
                         "needs_individual_event_evidence")

    def test_unknown_source_rotates_distinct_event_examples_without_more_requests(self):
        row = queue()
        row["sameHostEventLeads"] = row["eventLeads"] = 2
        row["examples"].append({
            "sourcePage": LISTING,
            "eventUrl": "https://unknown-venue.fr/agenda/broken-show/",
            "date": "2027-03-04",
        })
        reads = []
        def fetch(url, cache):
            reads.append(url)
            if url == DETAIL:
                return html_event()
            return "<html><h1>No structured event</h1></html>"
        statuses = []
        # One eligible domain is assigned to the final daily scan slot;
        # rotate its event example on two consecutive calendar days.
        for delta in (0, 1):
            reads.clear()
            result = probe.build(
                report([row]), TODAY + dt.timedelta(days=delta),
                slot=2, fetch=fetch)
            check = result["sourceChecks"][0]
            statuses.append(check["status"])
            self.assertEqual(len(reads), 2)  # listing + ONE detail per host
            self.assertFalse(check["publicationAllowed"])
            self.assertFalse(check["automaticTrustGranted"])
            self.assertFalse(result["automaticTrustGranted"])
        self.assertEqual(set(statuses), {
            "needs_independent_official_corroboration",
            "needs_individual_event_evidence",
        })

    def test_unknown_source_rotator_rejects_other_hosts_and_is_stable(self):
        row = queue()
        row["examples"].append({
            "sourcePage": "https://evil.example.org/agenda/",
            "eventUrl": "https://unknown-venue.fr/agenda/evil/",
            "date": "2027-03-04",
        })
        for slot in (0, 1, 2):
            selected = probe.rotating_example(row, TODAY, slot)
            self.assertEqual(selected["eventUrl"], DETAIL)
        self.assertEqual(probe.rotating_example(row, TODAY, 0),
                         probe.rotating_example(row, TODAY, 0))

    def test_nested_graph_official_event_is_detected_without_trusting_source(self):
        page = ('<html><script type="application/ld+json">'
                + json.dumps({"@context": "https://schema.org",
                              "@graph": [
                                  {"@type": "Organization", "name": "Venue"},
                                  {"@type": "https://schema.org/MusicEvent",
                                   "name": "Unknown metal band",
                                   "url": DETAIL,
                                   "startDate": "2027-03-03T20:00:00+01:00"}]})
                + '</script></html>')
        self.assertTrue(probe.event_indicators(page, DETAIL, "2027-03-03"))
        self.assertFalse(probe.event_indicators(page, DETAIL, "2027-03-04"))
        self.assertFalse(probe.event_indicators(
            page, "https://evil.example.org/show", "2027-03-03"))
        cancelled = page.replace(
            '"startDate": "2027-03-03T20:00:00+01:00"',
            '"eventStatus": "https://schema.org/EventCancelled", '
            '"startDate": "2027-03-03T20:00:00+01:00"')
        self.assertFalse(probe.event_indicators(
            cancelled, DETAIL, "2027-03-03"))

    def test_page_claim_cannot_grant_trust_or_event_approval(self):
        before = report([queue()])
        untouched = copy.deepcopy(before)
        def fetch(url, _):
            return html_event() if url == DETAIL else "<html>Fake concert agenda</html>"
        result = probe.build(before, TODAY, slot=2, fetch=fetch)
        self.assertEqual(before, untouched)
        self.assertFalse(result["sourceChecks"][0]["independentCorroborationVerified"])
        self.assertFalse(result["sourceChecks"][0]["publicationAllowed"])
        self.assertFalse(result["sourceChecks"][0]["automaticTrustGranted"])

    def test_wrong_date_fake_event_and_unstructured_page_cannot_qualify(self):
        for body in ("<html>New band 2027-03-03</html>",
                     html_event(date="2027-03-04"),
                     html_event(url="https://evil.example.org/show"),
                     html_event(kind="TheaterEvent")):
            with self.subTest(body=body[:100]):
                result = probe.build(report([queue()]), TODAY, slot=2,
                    fetch=lambda url, cache: (
                        body if url == DETAIL else "<html>Listing</html>"))
                self.assertEqual(
                    result["sourceChecks"][0]["status"],
                    "needs_individual_event_evidence")
                self.assertFalse(result["sourceChecks"][0]["matchingStructuredDate"])

    def test_fail_closed_on_network_and_robots_errors(self):
        for error in (ValueError("robots.txt"), OSError("dns failure"),
                      TimeoutError("timeout")):
            def broken(url, cache):
                raise error
            result = probe.build(report([queue()]), TODAY, slot=2, fetch=broken)
            self.assertEqual(result["sourceChecks"][0]["status"],
                             "held_unverifiable_source")
            self.assertFalse(result["sourceChecks"][0]["firstPartyPageFetched"])
            self.assertFalse(result["automaticTrustGranted"])

    def test_cadence_report_distinguishes_deferred_stages_without_approving(self):
        for stage in ("source_page", "event_detail"):
            def fetch(url, cache):
                if stage == "event_detail" and url == LISTING:
                    return "<html>Listing</html>"
                raise probe.FetchHeld("robots_delay_deferred", "private URL",
                                      retry_after_seconds=30)
            result = probe.build(report([queue()]), TODAY, slot=2, fetch=fetch)
            row = result["sourceChecks"][0]
            self.assertEqual(row["status"], "deferred_source_cadence")
            self.assertEqual(row["fetchHoldCode"], "robots_delay_deferred")
            self.assertEqual(row["retryAfterSeconds"], 30)
            self.assertEqual(row["deferredFetchStage"], stage)
            self.assertEqual(result["statusCounts"], {"deferred_source_cadence": 1})
            self.assertFalse(row["publicationAllowed"])
            self.assertFalse(row["automaticTrustGranted"])
            self.assertNotIn("private URL", json.dumps(result))
            self.assertNotIn(DETAIL, json.dumps(result))

    def test_invalid_or_unrelated_retry_hints_never_schedule(self):
        for code, hint in (
            ("robots_denied", 30), ("http_rate_limit", 30),
            ("robots_delay_deferred", None), ("robots_delay_deferred", True),
            ("robots_delay_deferred", 0), ("robots_delay_deferred", 86401),
            ("robots_delay_deferred", "30"), ("robots_delay_deferred", 1.5),
        ):
            def fetch(url, cache):
                raise probe.FetchHeld(code, "private URL", retry_after_seconds=hint)
            row = probe.build(report([queue()]), TODAY, slot=2,
                              fetch=fetch)["sourceChecks"][0]
            self.assertEqual(row["status"], "held_unverifiable_source")
            self.assertEqual(row["fetchHoldCode"], code)
            self.assertNotIn("retryAfterSeconds", row)
            self.assertNotIn("deferredFetchStage", row)

    def test_durable_cadence_retries_exact_detail_across_days(self):
        entry = queue()
        now = [1000.0]
        calls = []
        def defer_detail(url, cache):
            calls.append(url)
            if url == LISTING:
                return "<html>Listing</html>"
            raise probe.FetchHeld("robots_delay_deferred", "private",
                                  retry_after_seconds=30)
        first = probe.build(report([entry]), TODAY, slot=2, fetch=defer_detail,
                            clock=lambda: now[0])
        self.assertEqual(calls, [LISTING, DETAIL])
        pending = first["cadenceQueue"]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["stage"], "event_detail")
        self.assertEqual(pending[0]["notBeforeEpoch"], 1030)
        self.assertNotIn(DETAIL, json.dumps(pending))
        self.assertNotIn(LISTING, json.dumps(pending))
        now[0] = 1029
        calls.clear()
        early = probe.build(report([entry]), TODAY, slot=2, fetch=defer_detail,
                            previous_report=first, clock=lambda: now[0])
        self.assertEqual(calls, [])
        self.assertEqual(early["cadenceQueue"], pending)
        # Rotation would otherwise pick a different event the following day.
        entry["examples"].append(dict(entry["examples"][0],
                                      eventUrl=LISTING + "another-show/"))
        now[0] = 1030
        def fetch(url, cache):
            calls.append(url)
            return html_event()
        last = probe.build(report([entry]), TODAY + dt.timedelta(days=1),
                           slot=0, fetch=fetch, previous_report=early,
                           clock=lambda: now[0])
        self.assertEqual(calls, [DETAIL])
        self.assertEqual(last["cadenceQueue"], [])
        self.assertEqual(last["cadenceResumedCount"], 1)
        row = last["sourceChecks"][0]
        self.assertTrue(row["firstPartyPagePreviouslyFetched"])
        self.assertFalse(row["firstPartyPageFetched"])
        self.assertTrue(row["matchingStructuredDate"])
        self.assertFalse(row["publicationAllowed"])

    def test_durable_cadence_requeues_and_invalidates_changed_example(self):
        entry = queue()
        def defer(url, cache):
            raise probe.FetchHeld("robots_delay_deferred", "private",
                                  retry_after_seconds=30)
        first = probe.build(report([entry]), TODAY, slot=2, fetch=defer,
                            clock=lambda: 1000)
        second = probe.build(report([entry]), TODAY, slot=2, fetch=defer,
                             previous_report=first, clock=lambda: 1030)
        self.assertEqual(second["cadenceResumedCount"], 1)
        self.assertEqual(second["cadenceQueue"][0]["stage"], "source_page")
        self.assertEqual(second["cadenceQueue"][0]["notBeforeEpoch"], 1060)
        changed = copy.deepcopy(entry)
        changed["examples"][0]["date"] = "2027-03-04"
        calls = []
        def fetch(url, cache):
            calls.append(url)
            return html_event(date="2027-03-04")
        last = probe.build(report([changed]), TODAY, slot=2, fetch=fetch,
                           previous_report=second, clock=lambda: 1031)
        self.assertEqual(last["cadenceQueueInvalidated"], 1)
        self.assertEqual(last["cadenceResumedCount"], 0)
        self.assertEqual(calls, [LISTING, DETAIL])
        self.assertEqual(last["cadenceQueue"], [])

    def test_durable_cadence_preserves_budget_and_ordinary_rotation(self):
        entries = [queue(host) for host in ("a.example.com", "b.example.com",
                                            "c.example.com", "d.example.com")]
        previous = {"schema": probe.SCHEMA, "automaticTrustGranted": False,
                    "publicationAllowed": False, "cadenceQueue": [
                        {"host": entry["host"], "exampleKey": probe.example_key(entry["examples"][0]),
                         "stage": "event_detail", "notBeforeEpoch": 900 + i}
                        for i, entry in enumerate(entries[:3])]}
        calls = []
        def fetch(url, cache):
            calls.append(url)
            return "<html>Listing</html>"
        result = probe.build(report(entries), TODAY, slot=2, limit=3,
                             fetch=fetch, previous_report=previous,
                             clock=lambda: 1000)
        self.assertEqual(result["checkedHosts"], 3)
        self.assertEqual(result["cadenceResumedCount"], 2)
        self.assertEqual([row["host"] for row in result["sourceChecks"]],
                         ["a.example.com", "b.example.com", "d.example.com"])
        self.assertEqual([item["host"] for item in result["cadenceQueue"]],
                         ["c.example.com"])
        self.assertEqual(len(calls), 4)

    def test_durable_cadence_rejects_stale_or_invalid_pending_entries(self):
        entry = queue()
        base = {"host": entry["host"], "exampleKey": probe.example_key(entry["examples"][0]),
                "stage": "source_page", "notBeforeEpoch": 1030}
        for change in ({"host": "unlisted.example.com"}, {"exampleKey": "f" * 64},
                       {"stage": "untrusted_stage"}, {"notBeforeEpoch": True},
                       {"notBeforeEpoch": 999999999}):
            previous = {"schema": probe.SCHEMA, "automaticTrustGranted": False,
                        "publicationAllowed": False,
                        "cadenceQueue": [dict(base, **change)]}
            pending, invalidated = probe.recover_queue(previous, [entry], 1000)
            self.assertEqual(pending, {})
            self.assertEqual(invalidated, 1)
        pending, invalidated = probe.recover_queue(
            {"schema": probe.SCHEMA, "automaticTrustGranted": False,
             "publicationAllowed": False, "cadenceQueue": [base]}, [], 1000)
        self.assertEqual(pending, {})
        self.assertEqual(invalidated, 1)

    def test_reviewed_hosts_and_offsite_only_sources_cannot_be_scanned(self):
        trusted = queue("slhproductions.fr")
        trusted["alreadyReviewedAuthority"] = True
        offsite = queue("unknown-bar.fr")
        offsite["sameHostEventLeads"] = 0
        first_day = queue("new-once.fr", stable=0)
        def should_not_fetch(*args):
            raise AssertionError("No network for inadmissible source")
        result = probe.build(
            report([trusted, offsite, first_day]), TODAY,
            slot=0, fetch=should_not_fetch)
        self.assertEqual(result["eligibleUnknownHosts"], 0)
        self.assertEqual(result["sourceChecks"], [])

    def test_scans_rotate_across_many_unregistered_domains(self):
        rows = [queue(f"unknown-{i:03d}.fr") for i in range(215)]
        scanned = set()
        for day in range(24):
            for slot in (0, 1, 2):
                selected = probe.choose(
                    rows, TODAY + dt.timedelta(days=day), slot, 3)
                self.assertLessEqual(len(selected), 3)
                scanned.update(row["host"] for row in selected)
        self.assertEqual(len(scanned), 215)

    def test_untrusted_origin_validation(self):
        for url in (
            "http://newbar.fr/show",
            "https://localhost/show",
            "https://127.0.0.1/show",
            "https://private.local/show",
            "https://name:pwd@newbar.fr/show",
            "https://newbar.fr:8080/show",
            "https://newbar.fr/show#fragment",
            "https://newbar.fr.evil.example/show",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                probe.checked_uri(url, "newbar.fr")
        self.assertEqual(probe.checked_uri("https://newbar.fr/show/?q=x",
                                            "newbar.fr"), "/show/?q=x")

    def test_dns_rejects_mixed_private_and_public_results(self):
        def entry(ip):
            family = socket.AF_INET6 if ":" in ip else socket.AF_INET
            return (family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "",
                    (ip, 443))
        for ips in (
            ["8.8.8.8", "127.0.0.1"],
            ["8.8.8.8", "10.0.0.1"],
            ["8.8.8.8", "::1"],
            ["192.168.0.4"],
            ["::ffff:8.8.8.8"],
            ["64:ff9b::c0a8:0101"],
            ["64:ff9b:1::c0a8:0101"],
            ["2002:c0a8:0101::1"],
            ["2001:0000:4136:e378:8000:63bf:3fff:fdd2"],
            [],
        ):
            with self.subTest(ips=ips), patch.object(
                probe.socket, "getaddrinfo", return_value=[entry(ip) for ip in ips]
            ), self.assertRaises(ValueError):
                probe.public_ip_addresses("newbar.fr")
        with patch.object(probe.socket, "getaddrinfo",
                          return_value=[entry("8.8.8.8")]):
            self.assertEqual(probe.public_ip_addresses("newbar.fr"), ["8.8.8.8"])

    def test_dns_rejects_excessive_or_unexpected_address_families(self):
        answers = [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP,
             "", ("8.8.8.8", 443))
        ] * 33
        with patch.object(probe.socket, "getaddrinfo", return_value=answers), \
             self.assertRaises(ValueError):
            probe.public_ip_addresses("newbar.fr")
        wrong_family = [(socket.AF_UNIX, socket.SOCK_STREAM, 0,
                         "", ("8.8.8.8", 443))]
        with patch.object(probe.socket, "getaddrinfo",
                          return_value=wrong_family), self.assertRaises(ValueError):
            probe.public_ip_addresses("newbar.fr")

    def test_public_dns_prefers_ipv4_over_unroutable_ipv6(self):
        mixed = [
            (socket.AF_INET6, socket.SOCK_STREAM, socket.IPPROTO_TCP,
             "", ("2606:4700:4700::1111", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP,
             "", ("8.8.8.8", 443)),
        ]
        with patch.object(probe.socket, "getaddrinfo", return_value=mixed):
            self.assertEqual(probe.public_ip_addresses("newbar.fr"),
                             ["8.8.8.8", "2606:4700:4700::1111"])

    def test_unreachable_dns_transport_only_falls_back_to_audited_ip(self):
        calls = []
        def pinned(url, host, ip, cap=probe.MAX_BYTES):
            calls.append((url, ip))
            if ip == "8.8.8.8":
                raise OSError(101, "Network is unreachable")
            if url.endswith("/robots.txt"):
                return 200, "User-agent: *\nDisallow:\n"
            return 200, "<html>real concert</html>"
        with patch.object(probe, "public_ip_addresses",
                          return_value=["8.8.8.8", "2606:4700:4700::1111"]), \
             patch.object(probe, "request_pinned", side_effect=pinned):
            cache = {}
            self.assertEqual(
                probe.safe_fetch("https://newbar.fr/agenda/", cache),
                "<html>real concert</html>")
        self.assertEqual([ip for _, ip in calls],
                         ["8.8.8.8", "2606:4700:4700::1111",
                          "2606:4700:4700::1111"])
        self.assertEqual(cache["newbar.fr"][0], "2606:4700:4700::1111")

    def test_openagenda_transient_tls_retry_stays_on_audited_ip(self):
        calls = []
        def pinned(url, host, ip, cap=probe.MAX_BYTES):
            calls.append((url, host, ip))
            if len(calls) == 1:
                raise TimeoutError("temporary TLS network delay")
            if url.endswith("/robots.txt"):
                return 200, "User-agent: *\nAllow: /agendas/\n"
            return 200, '{"total": 1}'
        with patch.object(probe, "public_ip_addresses",
                          return_value=["8.8.8.8"]), \
             patch.object(probe, "request_pinned", side_effect=pinned):
            cache = {}
            result = probe.safe_fetch(
                "https://openagenda.com/agendas/9969608/events.json", cache)
        self.assertEqual(result, '{"total": 1}')
        self.assertEqual(len(calls), 3)
        self.assertTrue(all(ip == "8.8.8.8" for _, _, ip in calls))
        self.assertEqual(calls[0][0], calls[1][0])
        self.assertEqual(cache["openagenda.com"][0], "8.8.8.8")

    def test_no_unbounded_retry_or_robots_bypass(self):
        calls = []
        def unreachable(*args, **kwargs):
            calls.append(args)
            raise OSError("no route")
        with patch.object(probe, "public_ip_addresses",
                          return_value=["8.8.8.8"]), \
             patch.object(probe, "request_pinned", side_effect=unreachable):
            with self.assertRaisesRegex(ValueError, "transports unavailable"):
                probe.safe_fetch("https://openagenda.com/agendas/123/events.json", {})
            self.assertEqual(len(calls), 2)
            calls.clear()
            with self.assertRaisesRegex(ValueError, "transports unavailable"):
                probe.safe_fetch("https://unknown-venue.fr/agenda/", {})
            self.assertEqual(len(calls), 1)

        calls.clear()
        def forbidden(url, host, ip, cap=probe.MAX_BYTES):
            calls.append(url)
            return 200, "User-agent: *\nDisallow: /agendas/\n"
        with patch.object(probe, "public_ip_addresses",
                          return_value=["8.8.8.8"]), \
             patch.object(probe, "request_pinned", side_effect=forbidden):
            with self.assertRaisesRegex(ValueError, "robots.txt"):
                probe.safe_fetch("https://openagenda.com/agendas/123/events.json", {})
        self.assertEqual(calls, ["https://openagenda.com/robots.txt"])

    def test_safe_fetch_keeps_pinned_ip_and_robots_policy(self):
        calls = []
        def fake_request(url, host, ip, cap=probe.MAX_BYTES):
            calls.append((url,host,ip))
            if url.endswith("/robots.txt"):
                return 200, "User-agent: *\nDisallow: /hidden/\nAllow: /agenda/\n"
            return 200, "<html>Event</html>"
        with patch.object(probe, "public_ip_addresses", return_value=["8.8.8.8"]), \
             patch.object(probe, "request_pinned", side_effect=fake_request):
            cache = {}
            self.assertEqual(probe.safe_fetch("https://newbar.fr/agenda/", cache),
                             "<html>Event</html>")
            self.assertEqual(len(calls), 2)
            self.assertTrue(all(ip == "8.8.8.8" for _, _, ip in calls))
            with self.assertRaisesRegex(ValueError, "robots.txt"):
                probe.safe_fetch("https://newbar.fr/hidden/secret/", cache)
            self.assertEqual(len(calls), 2)

    def test_common_robots_policy_preserves_access_and_cache_budget(self):
        for status, body in (
                (404, ""),
                (200, ""),
                (200, "# No exclusions"),
                (200, "Sitemap: https://unknown-venue.fr/sitemap.xml"),
                (200, "User-agent: OtherBot\nDisallow: /"),
                (200, "User-agent: *\nDisallow: /\nAllow: /agenda/"),
        ):
            with self.subTest(status=status, body=body):
                calls = []
                def request(url, host, ip, cap=probe.MAX_BYTES):
                    calls.append((url, ip, cap))
                    return (status, body) if url.endswith("/robots.txt") else (200, "official HTML")
                with patch.object(probe, "public_ip_addresses", return_value=["8.8.8.8"]), \
                     patch.object(probe, "request_pinned", side_effect=request):
                    cache = {}
                    self.assertEqual(probe.safe_fetch(LISTING, cache), "official HTML")
                    self.assertEqual(probe.safe_fetch(DETAIL, cache), "official HTML")
                    self.assertEqual([x[0] for x in calls],
                                     ["https://unknown-venue.fr/robots.txt", LISTING, DETAIL])
                    self.assertTrue(all(x[1] == "8.8.8.8" for x in calls))

    def test_common_robots_policy_holds_only_access_not_publication(self):
        for status, body in (
                (200, "<html>Not a robots policy</html>"),
                (200, "User-agent: *\nDisallow: /*metal-show/$"),
                (403, ""), (429, ""), (503, ""),
        ):
            with self.subTest(status=status, body=body):
                calls = []
                def request(url, host, ip, cap=probe.MAX_BYTES):
                    calls.append(url)
                    return status, body
                with patch.object(probe, "public_ip_addresses", return_value=["8.8.8.8"]), \
                     patch.object(probe, "request_pinned", side_effect=request):
                    with self.assertRaises(probe.FetchHeld) as caught:
                        probe.safe_fetch(DETAIL, {})
                    self.assertEqual(caught.exception.code, "robots_denied")
                    self.assertEqual(calls, ["https://unknown-venue.fr/robots.txt"])
        with patch.object(probe, "public_ip_addresses") as dns, \
             patch.object(probe, "request_pinned") as request:
            for host in ("sueurdemetal.com", "www.sueurdemetal.com", "agenda.sueurdemetal.com"):
                with self.assertRaisesRegex(probe.FetchHeld, "editorial collection policy"):
                    probe.safe_fetch("https://" + host + "/agenda/", {})
            dns.assert_not_called()
            request.assert_not_called()

    def test_paced_fetch_reuses_policy_without_extra_network_reads(self):
        from ondes_robots_policy import PacedPolicy
        now = [0.0]
        calls = []
        def request(url, host, ip, cap=probe.MAX_BYTES):
            calls.append((url, now[0]))
            return (200, "User-agent: *\nCrawl-delay: 5") if url.endswith("/robots.txt") else (200, "official HTML")
        class FakePaced(PacedPolicy):
            def __init__(self, policy):
                super().__init__(policy, clock=lambda: now[0],
                                 sleeper=lambda seconds: now.__setitem__(0, now[0] + seconds))
        with patch.object(probe, "public_ip_addresses", return_value=["8.8.8.8"]), \
             patch.object(probe, "request_pinned", side_effect=request), \
             patch.object(probe, "PacedPolicy", FakePaced):
            cache = {}
            self.assertEqual(probe.safe_fetch(LISTING, cache), "official HTML")
            self.assertEqual(probe.safe_fetch(DETAIL, cache), "official HTML")
            with self.assertRaises(probe.FetchHeld) as caught:
                probe.safe_fetch(DETAIL, cache)
            self.assertEqual(caught.exception.code, "robots_delay_deferred")
            self.assertEqual(caught.exception.retry_after_seconds, 5)
        self.assertEqual(calls, [("https://unknown-venue.fr/robots.txt", 0.0),
                                 (LISTING, 5.0), (DETAIL, 10.0)])

    def test_persistent_robots_cache_completes_long_delay_across_three_cycles(self):
        from ondes_robots_policy import PacedPolicy
        now = [1000.0]
        calls = []
        def request(url, host, ip, cap=probe.MAX_BYTES):
            calls.append((url, now[0], ip))
            if url.endswith("/robots.txt"):
                return 200, "User-agent: *\nCrawl-delay: 30"
            return 200, html_event() if url == DETAIL else "<html>Listing</html>"
        class FakePaced(PacedPolicy):
            def __init__(self, policy):
                super().__init__(policy, clock=lambda: now[0],
                                 sleeper=lambda seconds: now.__setitem__(0, now[0] + seconds))
        with patch.object(probe, "public_ip_addresses", return_value=["8.8.8.8"]) as dns, \
             patch.object(probe, "request_pinned", side_effect=request), \
             patch.object(probe, "PacedPolicy", FakePaced):
            first = probe.build(report([queue()]), TODAY, slot=2,
                                clock=lambda: now[0])
            self.assertEqual(first["cadenceQueue"][0]["stage"], "source_page")
            self.assertEqual(first["robotsCadenceCache"][0]["fetchedEpoch"], 1000)
            now[0] = 1030
            second = probe.build(report([queue()]), TODAY, slot=2,
                                 previous_report=first, clock=lambda: now[0])
            self.assertEqual(second["cadenceQueue"][0]["stage"], "event_detail")
            self.assertEqual(second["robotsCadenceCacheRestored"], 1)
            self.assertEqual(second["robotsCadenceCache"][0]["lastCompletedEpoch"], 1030)
            now[0] = 1060
            third = probe.build(report([queue()]), TODAY, slot=2,
                                previous_report=second, clock=lambda: now[0])
            self.assertEqual(third["cadenceQueue"], [])
            self.assertEqual(third["robotsCadenceCacheRestored"], 1)
            self.assertTrue(third["sourceChecks"][0]["matchingStructuredDate"])
            self.assertFalse(third["sourceChecks"][0]["publicationAllowed"])
            self.assertEqual(dns.call_count, 3)
        self.assertEqual(calls, [
            ("https://unknown-venue.fr/robots.txt", 1000.0, "8.8.8.8"),
            (LISTING, 1030.0, "8.8.8.8"), (DETAIL, 1060.0, "8.8.8.8")])

    def test_persistent_robots_cache_requires_fresh_dns_and_unexpired_policy(self):
        record = {"host": "unknown-venue.fr", "ip": "8.8.8.8", "agent": probe.AGENT,
                  "body": "User-agent: *\nCrawl-delay: 30",
                  "fetchedEpoch": 1000, "lastCompletedEpoch": 1000}
        previous = {"schema": probe.SCHEMA, "automaticTrustGranted": False,
                    "publicationAllowed": False, "robotsCadenceCache": [record]}
        for now, ips in ((1030, ["1.1.1.1"]),
                         (1000 + probe.ROBOTS_CACHE_TTL_SECONDS, ["8.8.8.8"])):
            cache = probe.CadenceCache(previous, clock=lambda: now)
            with patch.object(probe, "public_ip_addresses", return_value=ips), \
                 patch.object(probe, "request_pinned",
                              return_value=(200, "User-agent: *\nDisallow: /")) as request:
                with self.assertRaises(probe.FetchHeld) as caught:
                    probe.safe_fetch(DETAIL, cache)
                self.assertEqual(caught.exception.code, "robots_denied")
                request.assert_called_once_with("https://unknown-venue.fr/robots.txt",
                                                "unknown-venue.fr", ips[0], cap=120_000)
            self.assertEqual(cache.restored, 0)
            self.assertEqual(cache.export(), [])
        cache = probe.CadenceCache(previous, clock=lambda: 1030)
        with patch.object(probe, "public_ip_addresses",
                          side_effect=probe.FetchHeld("unsafe_dns", "blocked")), \
             patch.object(probe, "request_pinned") as request:
            with self.assertRaises(probe.FetchHeld):
                probe.safe_fetch(DETAIL, cache)
            request.assert_not_called()

    def test_persistent_robots_cache_reparses_path_and_rejects_bad_records(self):
        record = {"host": "unknown-venue.fr", "ip": "8.8.8.8", "agent": probe.AGENT,
                  "body": "User-agent: *\nCrawl-delay: 30\nDisallow: /agenda/",
                  "fetchedEpoch": 1000, "lastCompletedEpoch": 1000}
        previous = {"schema": probe.SCHEMA, "automaticTrustGranted": False,
                    "publicationAllowed": False, "robotsCadenceCache": [record]}
        cache = probe.CadenceCache(previous, clock=lambda: 1030)
        with patch.object(probe, "public_ip_addresses", return_value=["8.8.8.8"]), \
             patch.object(probe, "request_pinned") as request:
            with self.assertRaises(probe.FetchHeld) as caught:
                probe.safe_fetch(DETAIL, cache)
            self.assertEqual(caught.exception.code, "robots_denied")
            request.assert_not_called()
        for change in ({"agent": "other-bot"}, {"fetchedEpoch": 1031},
                       {"lastCompletedEpoch": 1031}, {"lastCompletedEpoch": True},
                       {"body": "x" * (probe.ROBOTS_RESPONSE_CAP + 1)},
                       {"host": "sueurdemetal.com"}, {"ip": "invalid"}):
            malformed = dict(previous, robotsCadenceCache=[dict(record, **change)])
            self.assertEqual(probe.CadenceCache(malformed, clock=lambda: 1030).export(), [])

    def test_registered_html_cap_keeps_default_robots_and_pinned_limits(self):
        calls = []
        def request(url, host, ip, cap=probe.MAX_BYTES):
            calls.append((url, ip, cap))
            if url.endswith("/robots.txt"):
                return 200, "User-agent: *\nDisallow: /hidden/\n"
            return 200, "public HTML"
        with patch.object(probe, "public_ip_addresses", return_value=["8.8.8.8"]), \
             patch.object(probe, "request_pinned", side_effect=request):
            cache = {}
            probe.safe_fetch(DETAIL, cache, page_cap=probe.REGISTERED_VENUE_HTML_BYTES)
            probe.safe_fetch(LISTING, cache)
            self.assertEqual([x[2] for x in calls], [120_000, 1_200_000, 400_000])
            self.assertTrue(all(x[1] == "8.8.8.8" for x in calls))
            with self.assertRaisesRegex(ValueError, "robots.txt"):
                probe.safe_fetch("https://unknown-venue.fr/hidden/", cache,
                                 page_cap=probe.REGISTERED_VENUE_HTML_BYTES)
            for cap in (0, 1_200_001, None, True):
                with self.assertRaisesRegex(ValueError, "page cap"):
                    probe.safe_fetch(DETAIL, cache, page_cap=cap)
            self.assertEqual(len(calls), 3)

    def test_fetch_hold_codes_preserve_http_denials_and_close_connection(self):
        for status, code in ((301, "http_redirect"), (302, "http_redirect"),
                             (403, "http_access_denied"), (429, "http_rate_limit"),
                             (503, "http_other_status")):
            with self.subTest(status=status), patch.object(probe, "PinnedHTTPS") as connection:
                response = connection.return_value.getresponse.return_value
                response.status = status
                with self.assertRaises(probe.FetchHeld) as caught:
                    probe.request_pinned(DETAIL, "unknown-venue.fr", "8.8.8.8")
                self.assertEqual(caught.exception.code, code)
                response.read.assert_not_called()
                connection.return_value.close.assert_called_once()

    def test_fetch_hold_codes_distinguish_robots_and_missing_page(self):
        def fake_request(url, host, ip, cap=probe.MAX_BYTES):
            if url.endswith("/robots.txt"):
                return 200, "User-agent: *\nDisallow: /hidden/\n"
            return 404, ""
        with patch.object(probe, "public_ip_addresses", return_value=["8.8.8.8"]), \
             patch.object(probe, "request_pinned", side_effect=fake_request):
            cache = {}
            with self.assertRaises(probe.FetchHeld) as caught:
                probe.safe_fetch("https://unknown-venue.fr/hidden/page", cache)
            self.assertEqual(caught.exception.code, "robots_denied")
            with self.assertRaises(probe.FetchHeld) as caught:
                probe.safe_fetch(DETAIL, cache)
            self.assertEqual(caught.exception.code, "page_missing")

    def test_registered_html_response_cap_is_hard_and_not_truncated(self):
        class Response:
            status = 200
            def read(self, n):
                return b"x" * n
        with patch.object(probe, "PinnedHTTPS") as connection:
            connection.return_value.getresponse.return_value = Response()
            with self.assertRaisesRegex(ValueError, "response over cap"):
                probe.request_pinned(DETAIL, "unknown-venue.fr", "8.8.8.8",
                                     cap=probe.REGISTERED_VENUE_HTML_BYTES)
            connection.return_value.close.assert_called_once()

    def test_redirects_are_not_followed_even_on_same_host(self):
        class FakeResponse:
            status = 302
            def read(self, cap):
                return b""
        class FakeConnection:
            def __init__(self, *a, **kw):
                pass
            def request(self, *a, **kw):
                pass
            def getresponse(self):
                return FakeResponse()
            def close(self):
                pass
        with patch.object(probe, "PinnedHTTPS", FakeConnection):
            with self.assertRaisesRegex(ValueError, "non-success"):
                probe.request_pinned("https://newbar.fr/event/", "newbar.fr",
                                     "8.8.8.8")

    def test_invalid_queue_fails_closed(self):
        for invalid in (
            {}, {"schema": intake.SCHEMA, "reviewQueue": []},
            {**report([]), "publicationAllowed": True},
            {**report([]), "automaticTrustGranted": True},
        ):
            with self.assertRaises(ValueError):
                probe.build(invalid, TODAY)


if __name__ == "__main__":
    unittest.main()
