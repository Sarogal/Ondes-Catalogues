"""Private diagnostics distinguish transport and extraction without retries."""
from http.client import IncompleteRead
import unittest

from curated_future_lead_watch import scan
from curated_future_review import build_dossiers
from test_curated_ticket_pair import LEAD, TODAY, TICKET


class CuratedPrimaryDiagnosticsTests(unittest.TestCase):
    def test_bounded_failure_vocabulary_is_persisted_without_exception_text(self):
        for exc, code in (
            (ValueError("reviewed source held by robots policy"), "ROBOTS_HELD"),
            (ValueError("Forbidden or excessive redirect"), "REDIRECT_REJECTED"),
            (ValueError("https://private.invalid/error"), "VALIDATION_REJECTED"),
            (IncompleteRead(b"private-content"), "HTTP_INCOMPLETE"),
        ):
            state = {"schema": "grossesondes.source-watch.v1"}
            report = {"schema": "grossesondes.source-watch-report.v1", "date": TODAY}
            calls = []
            def fetch(url):
                calls.append(url)
                raise exc
            result = scan(report, state, [LEAD], {"festivals": []}, TODAY, fetch=fetch, limit=1)
            self.assertEqual(len(calls), 1)
            self.assertEqual(result[0]["private_diagnostic_code"], code)
            self.assertNotIn(LEAD["id"], state["curated_future_lead_observations"])
            dossier = build_dossiers([LEAD], state, {"festivals": []}, TODAY)["dossiers"][0]
            self.assertEqual(dossier["last_primary_diagnostic_private"], {"observed_at": TODAY, "code": code})
            self.assertFalse(dossier["publication_authorized"])
            self.assertNotIn("private.invalid", str(state))
            self.assertNotIn("private-content", str(state))

    def test_visible_date_or_identity_failure_and_success_remain_distinct(self):
        examples = (
            (TICKET.replace("26 et 27 mars 2027", "dates non annoncées"), "DATE_NOT_VISIBLE"),
            (TICKET.replace("Ragefest", "Autre festival"), "IDENTITY_NOT_VISIBLE"),
            ("<p>incomplet</p>", "BODY_OR_VISIBLE_TEXT_UNUSABLE"),
            (TICKET, "PRIMARY_BILL_VISIBLE"),
        )
        for html, code in examples:
            state = {"schema": "grossesondes.source-watch.v1"}
            report = {"schema": "grossesondes.source-watch-report.v1", "date": TODAY}
            result = scan(report, state, [LEAD], {"festivals": []}, TODAY,
                          fetch=lambda _: html, limit=1)
            self.assertEqual(result[0]["private_diagnostic_code"], code)
            dossier = build_dossiers([LEAD], state, {"festivals": []}, TODAY)["dossiers"][0]
            self.assertEqual(dossier["last_primary_diagnostic_private"]["code"], code)
            state["curated_future_lead_diagnostics"][LEAD["id"]]["code"] = "private URL"
            dossier = build_dossiers([LEAD], state, {"festivals": []}, TODAY)["dossiers"][0]
            self.assertIsNone(dossier["last_primary_diagnostic_private"])


if __name__ == "__main__":
    unittest.main()
