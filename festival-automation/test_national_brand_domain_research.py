"""Bounded national brand-domain fallback, independent of ticket provider."""
import unittest
from unittest.mock import patch, Mock

from national_brand_domain_research import (
    brand_domain_candidate, research_brand_domain, brand_private_proposal,
)

TODAY = "2026-11-26"
NAME = "Festival Nocturne Sauvage 2026 - 4J PASS (4-events)"
TITLE = "Nocturne Sauvage 2026"
SITE = "https://nocturnesauvage.fr/"
LEAD = {"name_hint": NAME, "edition_year_hint": 2026, "observed_at": TODAY,
        "review_only": True, "publication_authorized": False,
        "safe_to_publish": False}


class BrandDomainResearchTests(unittest.TestCase):
    def test_bounded_single_candidate(self):
        self.assertEqual(brand_domain_candidate(NAME, 2026), (TITLE, SITE))
        for name in ("Festival Rock Metal 2026 - 4J PASS",
                     "Festival Nocturne Sauvage 2025 - 4J PASS",
                     "Nocturne Sauvage 2026", "https://example.org 2026 - 4J PASS"):
            self.assertIsNone(brand_domain_candidate(name, 2026))

    @patch("national_brand_domain_research.verify_first_party_claims")
    def test_fresh_validated_lead_and_exact_title_only(self, verify):
        fetch = Mock()
        verify.return_value = (("2026-12-01", "2026-12-05"), None)
        report = research_brand_domain(LEAD, TITLE, 2026, TODAY, fetch=fetch)
        verify.assert_called_once()
        self.assertEqual(verify.call_args.args, (SITE, TITLE, TODAY))
        self.assertTrue(callable(verify.call_args.kwargs['fetch']))
        self.assertEqual(report["status"], "FIRST_PARTY_BRAND_EDITION_REVIEW_ONLY")
        self.assertFalse(report["publication_authorized"])
        self.assertEqual(report["dates_review_only"], ["2026-12-01", "2026-12-05"])
        verify.reset_mock()
        for lead in (dict(LEAD, observed_at="2026-11-25"),
                     dict(LEAD, publication_authorized=True),
                     dict(LEAD, safe_to_publish=True)):
            self.assertEqual(research_brand_domain(lead, TITLE, 2026, TODAY)["status"],
                             "NO_BRAND_DOMAIN_CANDIDATE")
        research_brand_domain(LEAD, "Unrelated Festival 2026", 2026, TODAY)
        verify.assert_not_called()

    @patch("national_brand_domain_research.verify_first_party_claims", return_value=None)
    def test_no_domain_or_dates_without_first_party_proof(self, verify):
        report = research_brand_domain(LEAD, TITLE, 2026, TODAY)
        self.assertEqual(report["status"], "BRAND_DOMAIN_OR_EDITION_UNPROVEN")
        self.assertIsNone(report["site_review_only"])
        self.assertIsNone(report["dates_review_only"])
        self.assertEqual(verify.call_count, 2)

    @patch("national_brand_domain_research.verify_first_party_claims")
    def test_proposal_rederived_and_independently_rechecked(self, verify):
        from grossesondes_first_party_direct_edition import independently_verify, PROOF_MODE
        verify.return_value = (("2026-12-01", "2026-12-05"), None)
        report = research_brand_domain(LEAD, TITLE, 2026, TODAY)
        proposal = brand_private_proposal(LEAD, TITLE, 2026, TODAY, report)
        self.assertIsNotNone(proposal)
        self.assertEqual(proposal["proofMode"], PROOF_MODE)
        self.assertEqual(proposal["startDate"], "2026-12-01")
        self.assertEqual(proposal["endDate"], "2026-12-05")
        self.assertIsNone(proposal["city"])
        self.assertIsNone(brand_private_proposal(
            LEAD, TITLE, 2026, TODAY, dict(report, site_review_only="https://another.fr/")))
        self.assertIsNone(brand_private_proposal(
            LEAD, TITLE, 2026, TODAY, dict(report, publication_authorized=True)))
        with patch("grossesondes_first_party_direct_edition.verify_first_party_claims",
                   return_value=None) as refetch:
            self.assertIsNone(independently_verify(proposal, TODAY))
            refetch.assert_called_once()
        with patch("grossesondes_first_party_direct_edition.verify_first_party_claims",
                   return_value=(("2026-12-02", "2026-12-05"), None)):
            self.assertIsNone(independently_verify(proposal, TODAY))
        with patch("grossesondes_first_party_direct_edition.verify_first_party_claims",
                   return_value=verify.return_value):
            self.assertIsNotNone(independently_verify(proposal, TODAY))

    def test_national_preflight_routes_only_fresh_qualified_brand_proposal(self):
        import national_openagenda_linked_primary_preflight as preflight
        url = "https://openagenda.com/agenda/events/example"
        source = {"dossier_id": "national-example1", "url": url,
                  "title": TITLE, "year": 2026}
        lead = dict(LEAD, source_url=url)
        report = {"schema": preflight.SCHEMA, "as_of": TODAY,
                  "review_only": True, "safe_to_publish": False,
                  "publication_authorized": False, "publications": 0,
                  "rows": [{"dossier_id": source["dossier_id"],
                            "event_ref_review_only": url,
                            "status": "OPENAGENDA_OFFICIAL_LINK_UNPROVEN",
                            "publication_authorized": False,
                            "brand_domain_research_review_only": {
                                "status": "FIRST_PARTY_BRAND_EDITION_REVIEW_ONLY",
                                "review_only": True, "publication_authorized": False,
                                "safe_to_publish": False, "site_review_only": SITE,
                                "dates_review_only": ["2026-12-01", "2026-12-05"],
                                "city_review_only": None}}]}
        with patch.object(preflight, "eligible", return_value=[source]), \
             patch.object(preflight, "validated_openagenda_leads", return_value=[lead]):
            result = preflight.stable_private_proposals({}, {}, {}, report, TODAY)
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0]["officialSite"], SITE)
        with patch.object(preflight, "eligible", return_value=[source]), \
             patch.object(preflight, "validated_openagenda_leads", return_value=[]):
            self.assertEqual(preflight.stable_private_proposals({}, {}, {}, report, TODAY), [])

    def test_gothic_genres_are_explicit_first_party_evidence(self):
        from grossesondes_first_party_direct_edition import branded_official_site
        for genre in ("goth", "gothique", "deathrock", "cold wave", "darkwave", "post-punk"):
            html = "<h1>Festival Nocturne Sauvage</h1><p>Musique " + genre + "</p>"
            self.assertTrue(branded_official_site(SITE, TITLE, html), genre)
        self.assertFalse(branded_official_site(SITE, TITLE,
                         "<h1>Festival Nocturne Sauvage</h1><p>Musique classique</p>"))

    def test_ordinary_explicit_festival_titles_can_nominate_one_domain(self):
        self.assertEqual(brand_domain_candidate("Festival Nocturne Sauvage 2027", 2027),
                         ("Festival Nocturne Sauvage 2027", "https://festivalnocturnesauvage.fr/"))
        self.assertEqual(brand_domain_candidate("Nocturne Sauvage Fest 2027", 2027),
                         ("Nocturne Sauvage Fest 2027", "https://nocturnesauvagefest.fr/"))
        for name in ("Nocturne Sauvage 2027", "Festival Rock Metal 2027",
                     "Festival Nocturne Sauvage 2026", "Festival 2026 Nocturne 2027",
                     "Concert Festival Nocturne 2027", "Festival Nocturne 2027 - Soirée",
                     "Festival Nocturne https://example.org 2027"):
            self.assertIsNone(brand_domain_candidate(name, 2027), name)

    @patch("national_brand_domain_research.verify_first_party_claims")
    def test_ordinary_title_uses_existing_independent_publisher_contract(self, verify):
        title = "Festival Nocturne Sauvage 2027"
        site = "https://festivalnocturnesauvage.fr/"
        lead = dict(LEAD, name_hint=title, edition_year_hint=2027)
        verify.return_value = (("2027-06-12", "2027-06-13"), None)
        report = research_brand_domain(lead, title, 2027, TODAY)
        verify.assert_called_once()
        self.assertEqual(verify.call_args.args, (site, title, TODAY))
        proposal = brand_private_proposal(lead, title, 2027, TODAY, report)
        self.assertIsNotNone(proposal)
        self.assertEqual(proposal["officialSite"], site)
        self.assertFalse(report["publication_authorized"])
        with patch("grossesondes_first_party_direct_edition.verify_first_party_claims",
                   return_value=None):
            from grossesondes_first_party_direct_edition import independently_verify
            self.assertIsNone(independently_verify(proposal, TODAY))

    @patch("national_brand_domain_research.verify_first_party_claims")
    def test_com_fallback_is_bounded_and_rederived(self, verify):
        com = "https://nocturnesauvage.com/"
        self.assertEqual(brand_domain_candidate(NAME, 2026, suffix="com"), (TITLE, com))
        self.assertIsNone(brand_domain_candidate(NAME, 2026, suffix="org"))
        verify.side_effect = [None, (("2026-12-01", "2026-12-05"), None)]
        report = research_brand_domain(LEAD, TITLE, 2026, TODAY)
        self.assertEqual([call.args[0] for call in verify.call_args_list], [SITE, com])
        self.assertEqual(report["site_review_only"], com)
        self.assertFalse(report["publication_authorized"])
        proposal = brand_private_proposal(LEAD, TITLE, 2026, TODAY, report)
        self.assertIsNotNone(proposal)
        self.assertEqual(proposal["officialSite"], com)
        self.assertIsNone(brand_private_proposal(LEAD, TITLE, 2026, TODAY,
                          dict(report, site_review_only="https://other.com/")))
        self.assertIsNone(brand_private_proposal(LEAD, TITLE, 2026, TODAY,
                          dict(report, site_review_only="https://nocturnesauvage.org/")))

    @patch("national_brand_domain_research.branded_official_site", return_value=True)
    @patch("national_brand_domain_research.verify_first_party_claims")
    def test_branded_fr_without_edition_proof_does_not_fall_back(self, verify, branded):
        def reject(site, title, today, *, fetch):
            fetch(site)
            return None
        verify.side_effect = reject
        report = research_brand_domain(LEAD, TITLE, 2026, TODAY,
                                      fetch=Mock(return_value="<h1>Official</h1>"))
        verify.assert_called_once()
        self.assertEqual(report["status"], "BRAND_DOMAIN_OR_EDITION_UNPROVEN")
        self.assertIsNone(report["site_review_only"])

    def test_real_verifier_respects_429_without_alternate_guess(self):
        from dns_pinned_https import OfficialHTTPStatusError
        fetch = Mock(side_effect=OfficialHTTPStatusError(429))
        report = research_brand_domain(LEAD, TITLE, 2026, TODAY, fetch=fetch)
        fetch.assert_called_once_with(SITE)
        self.assertEqual(report["status"], "BRAND_DOMAIN_RATE_LIMITED")
        self.assertFalse(report["publication_authorized"])
        self.assertIsNone(report["site_review_only"])
        self.assertIsNone(brand_private_proposal(LEAD, TITLE, 2026, TODAY, report))

    def test_real_verifier_rejects_unrelated_com_after_missing_fr(self):
        from dns_pinned_https import OfficialHTTPStatusError
        from unittest.mock import call
        com = "https://nocturnesauvage.com/"
        fetch = Mock(side_effect=[OfficialHTTPStatusError(404),
                                  "<h1>Festival de cuisine</h1><p>2026</p>"])
        report = research_brand_domain(LEAD, TITLE, 2026, TODAY, fetch=fetch)
        self.assertEqual(fetch.call_args_list, [call(SITE), call(com)])
        self.assertEqual(report["status"], "BRAND_DOMAIN_OR_EDITION_UNPROVEN")
        self.assertIsNone(report["site_review_only"])
        self.assertFalse(report["publication_authorized"])
