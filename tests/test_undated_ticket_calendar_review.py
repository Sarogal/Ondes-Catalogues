"""Offline date-review contract and production non-mutation checks."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "festival-automation"))

from official_ticket_links import provider_for_host, ticket_link_leads
from undated_ticket_calendar_review import (
    linked_undated_vendor, reciprocal_vendor_date_review,
)
from grossesondes_existing_official_updates import apply_independently_verified_updates

DAY = "2026-12-13"
SITE = "https://www.fictionmetalfest.fr/"
VENDOR = "https://billetterie.seetickets.fr/index-css5-fiction-pg1.html"
EVENT = "/fiction-metal-fest-pass-css5-fiction-pg101-ri123456.html"
ROW = {"slug": "fiction-metal-fest-2027", "name": "Fiction Metal Fest 2027",
       "officialSite": SITE, "status": "Dates à venir", "startDate": None,
       "endDate": None, "lineup": [], "bands": 0, "price": None,
       "showOnMap": False, "lat": None, "lon": None,
       "lastVerified": "2026-11-22", "auditSources": [SITE]}
HOME = '<main><a href="' + VENDOR + '">Billetterie en ligne</a></main>'
TITLE = "FICTION METAL FEST 2027 - PASS 3 JOURS"
DATES = "Du Vendredi 30/07/2027 au Dimanche 1/08/2027"
TICKETS = ('<a href="' + SITE + '">Site officiel</a>'
           '<a href="' + EVENT + '">' + TITLE + '</a>'
           '<a href="' + EVENT + '">' + DATES + '</a>')


class UndatedTicketCalendarReviewTests(unittest.TestCase):
    def proof(self, tickets=TICKETS, home=HOME, row=ROW):
        return reciprocal_vendor_date_review(row, home, VENDOR, tickets, DAY)

    def test_provider_classification_is_discovery_only(self):
        self.assertEqual(provider_for_host("billetterie.seetickets.fr"), "See Tickets")
        self.assertEqual(provider_for_host("www.seetickets.com"), "See Tickets")
        self.assertIsNone(provider_for_host("seetickets.fr.evil.example"))
        self.assertIsNone(provider_for_host("fakeseetickets.fr"))
        leads = ticket_link_leads(HOME, SITE, lambda _: True)
        self.assertEqual(len(leads), 1)
        self.assertFalse(leads[0]["publication_authorized"])

    def test_reciprocal_full_pass_cross_month(self):
        self.assertEqual(linked_undated_vendor(ROW, HOME, DAY), VENDOR)
        proof = self.proof()
        self.assertEqual((proof["startDate"], proof["endDate"]),
                         ("2027-07-30", "2027-08-01"))
        self.assertFalse(proof["publication_authorized"])

    def test_legacy_reciprocal_reference_requires_exact_https_charter(self):
        charter = SITE + "charte"
        old = TICKETS.replace(SITE, SITE.replace("https://", "http://"))
        link = '<a href="' + charter + '">' + charter + '</a>'
        proof = self.proof(old + link)
        self.assertEqual((proof["startDate"], proof["endDate"]),
                         ("2027-07-30", "2027-08-01"))
        self.assertFalse(proof["publication_authorized"])
        for invalid in (
            old,
            old + link.replace("https://", "http://"),
            old + link.replace("/charte", "/contact"),
            old + link.replace("<a ", "<a hidden "),
            old + link.replace("www.fictionmetalfest.fr", "www.fictionmetalfest.fr.evil.example"),
            old + link.replace("https://", "https://user@"),
            old.replace("http://www.", "http://evil.") + link,
            old + link + '<a href="https://other.example/">Site officiel</a>',
        ):
            with self.subTest(invalid=invalid):
                self.assertIsNone(self.proof(invalid))
        before = {"schema": 1, "generatedAt": DAY, "festivals": [deepcopy(ROW)]}
        calls = []
        def fetch(url):
            calls.append(url)
            return {SITE: HOME, VENDOR: old + link}[url]
        after, report = apply_independently_verified_updates(
            before, before, DAY, fetch=fetch, limit=1, tick=1,
            commune_resolver=lambda *_: None)
        self.assertEqual(after, before)
        self.assertEqual(calls, [SITE, VENDOR])
        self.assertEqual(report["undated_ticket_calendar_review"][0]["outcome"],
                         "RECIPROCAL_CALENDAR_PROOF")
        self.assertFalse(report["undated_ticket_calendar_review"][0]["publication_authorized"])

    def test_wrong_year_identity_duration_weekday_and_unbound_date(self):
        for tickets in (
            TICKETS.replace("2027", "2026"),
            TICKETS.replace("FICTION METAL FEST", "OTHER METAL FEST"),
            TICKETS.replace("PASS 3 JOURS", "PASS 2 JOURS"),
            TICKETS.replace("Vendredi", "Jeudi"),
            TICKETS.replace("1/08/2027", "2/08/2027"),
            TICKETS.replace('href="' + EVENT + '">' + DATES,
                            'href="/unrelated.html">' + DATES),
            TICKETS.replace(SITE, "https://www.fictionmetalfest.fr.evil.example/"),
            TICKETS.replace("Site officiel", "Autre site"),
            TICKETS.replace("<a ", "<a hidden "),
        ):
            with self.subTest(tickets=tickets):
                self.assertIsNone(self.proof(tickets))

    def test_no_hidden_or_ambiguous_official_link(self):
        self.assertIsNone(self.proof(home=HOME.replace("<a ", "<a hidden ")))
        self.assertIsNone(self.proof(home=HOME + (
            '<a href="https://www.billetweb.fr/other">Billetterie</a>')))
        self.assertIsNone(self.proof(row=dict(ROW, startDate="2027-07-30")))
        self.assertIsNone(self.proof(row=dict(ROW, cancelled=True)))

    def test_multiple_full_passes_are_not_reconciled(self):
        self.assertIsNone(self.proof(TICKETS + TICKETS.replace(EVENT, "/other.html")))

    def test_calendar_lane_preserves_one_vendor_budget_against_direct_review(self):
        from unittest.mock import patch
        before = {"schema": 1, "generatedAt": DAY, "festivals": [deepcopy(ROW)]}
        calls = []
        direct = "https://www.billetweb.fr/other-festival"
        def fetch(url):
            calls.append(url)
            return {SITE: HOME, VENDOR: TICKETS, direct: "<p>Other</p>"}[url]
        # Tick 4 is even, when the legacy direct-ticket lane would consume
        # the only vendor request before the unknown-date festival.
        with patch("grossesondes_existing_official_updates.signed_direct_ticket_targets",
                   return_value=[(direct, ROW)]), patch(
                   "grossesondes_existing_official_updates.review_signed_direct_ticket",
                   return_value=("UNPROVEN", 0, 0)):
            after, report = apply_independently_verified_updates(
                before, before, DAY, fetch=fetch, limit=1, tick=4,
                commune_resolver=lambda *_: None)
            self.assertEqual(after, before)
            self.assertTrue(report["ticket_calendar_reserved_lane"])
            self.assertEqual(report["signed_direct_ticket_review"], [])
            self.assertEqual(calls.count(VENDOR), 1)
            self.assertNotIn(direct, calls)
            self.assertEqual(report["undated_ticket_calendar_review"][0]["outcome"],
                             "RECIPROCAL_CALENDAR_PROOF")
            calls.clear()
            after, report = apply_independently_verified_updates(
                before, before, DAY, fetch=fetch, limit=1, tick=2,
                commune_resolver=lambda *_: None)
            self.assertEqual(after, before)
            self.assertFalse(report["ticket_calendar_reserved_lane"])
            self.assertEqual(calls.count(direct), 1)
            self.assertNotIn(VENDOR, calls)
            self.assertEqual(report["undated_ticket_calendar_review"][0]["outcome"],
                             "VENDOR_BUDGET_EXHAUSTED")

    def test_missing_vendor_link_is_reported_without_network_request(self):
        before = {"schema": 1, "generatedAt": DAY, "festivals": [deepcopy(ROW)]}
        calls = []
        def fetch(url):
            calls.append(url)
            return "<main><h1>Fiction Metal Fest</h1></main>"
        after, report = apply_independently_verified_updates(
            before, before, DAY, fetch=fetch, limit=1, tick=1,
            commune_resolver=lambda *_: None)
        self.assertEqual(after, before)
        self.assertEqual(calls, [SITE])
        self.assertEqual(report["undated_ticket_calendar_review"][0]["outcome"],
                         "NO_UNIQUE_VISIBLE_VENDOR_LINK")

    def test_rendered_organizer_proof_is_review_only(self):
        before = {"schema": 1, "generatedAt": DAY, "festivals": [deepcopy(ROW)]}
        calls = []
        raw = "<main><h1>Fiction Metal Fest</h1></main>"
        # The isolated snapshot has a larger, separately bounded byte limit.
        rendered = HOME + "<!--" + "x" * 650_000 + "-->"
        def fetch(url):
            calls.append(url)
            return {SITE: raw, VENDOR: TICKETS}[url]
        after, report = apply_independently_verified_updates(
            before, before, DAY, fetch=fetch, limit=1, tick=1,
            commune_resolver=lambda *_: None,
            browser_fetch={SITE: rendered}.__getitem__, browser_sites={SITE})
        self.assertEqual(after, before)
        self.assertEqual(calls.count(VENDOR), 1)
        review = report["undated_ticket_calendar_review"][0]
        self.assertEqual(review["outcome"], "RECIPROCAL_CALENDAR_PROOF")
        self.assertEqual(review["organizer_evidence"], "rendered")
        self.assertFalse(review["publication_authorized"])

    def test_raw_ambiguity_vetoes_rendered_seller_choice(self):
        before = {"schema": 1, "generatedAt": DAY, "festivals": [deepcopy(ROW)]}
        calls = []
        raw = HOME + '<a href="https://www.billetweb.fr/other">Billetterie</a>'
        def fetch(url):
            calls.append(url)
            return {SITE: raw, VENDOR: TICKETS}[url]
        after, report = apply_independently_verified_updates(
            before, before, DAY, fetch=fetch, limit=1, tick=1,
            commune_resolver=lambda *_: None,
            browser_fetch={SITE: HOME}.__getitem__, browser_sites={SITE})
        self.assertEqual(after, before)
        self.assertNotIn(VENDOR, calls)
        review = report["undated_ticket_calendar_review"][0]
        self.assertEqual(review["outcome"], "AMBIGUOUS_VISIBLE_VENDOR_LINKS")
        self.assertEqual(review["organizer_evidence"], "raw")

    def test_publisher_reports_proof_without_mutating_signed_catalogue(self):
        before = {"schema": 1, "generatedAt": DAY, "festivals": [deepcopy(ROW)]}
        calls = []
        def fetch(url):
            calls.append(url)
            return {SITE: HOME, VENDOR: TICKETS}[url]
        after, report = apply_independently_verified_updates(
            before, before, DAY, fetch=fetch, limit=1, tick=1,
            commune_resolver=lambda *_: None)
        self.assertEqual(after, before)
        self.assertEqual(report["accepted"], [])
        self.assertEqual(calls.count(VENDOR), 1)
        reviews = report["undated_ticket_calendar_review"]
        self.assertEqual(len(reviews), 1)
        self.assertEqual(reviews[0]["outcome"], "RECIPROCAL_CALENDAR_PROOF")
        self.assertFalse(reviews[0]["publication_authorized"])


if __name__ == "__main__":
    unittest.main()
