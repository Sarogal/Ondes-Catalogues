"""Synthetic-only tests for the pinned, count-only Motocultor diagnostic."""
import datetime as dt
import json
import unittest
from urllib.parse import parse_qs, urlsplit

from scripts import music_motocultor_archive_probe as probe

TODAY = dt.date(2026, 12, 18)


def fixture():
    html = ['<h2>Participations</h2><h3>Édition 2020</h3>',
            '<ul><li>Auraient dû jouer : Cancelled Example</li></ul>']
    for year, start in probe.DATES.items():
        html.append(f'<h3>Édition {year}<span class="mw-editsection">modifier</span></h3>')
        html.append('<ul>')
        for i, day in enumerate(probe.DAYS):
            labels = ('Example Alpha, Example Beta' if year == 2023
                      else 'Example Alpha / Comma, Band / Example Gamma')
            html.append(f'<li>{day} {start+i} août {year} : {labels}'
                        '<sup class="reference">[1]</sup></li>')
        html.append('</ul>')
    html.append('<h2>Notes et références</h2><ul><li>Not an artist</li></ul>')
    return ''.join(html)


def response(html=None, **changes):
    record = {"title": probe.TITLE, "revid": probe.REVISION, "text": html or fixture()}
    record.update(changes)
    return json.dumps({"parse": record}).encode()


class MotocultorArchiveProbeTests(unittest.TestCase):
    def test_exact_pinned_request(self):
        url = urlsplit(probe.request_url())
        self.assertEqual((url.scheme, url.netloc, url.path),
                         ("https", "fr.wikipedia.org", "/w/api.php"))
        args = parse_qs(url.query)
        self.assertEqual(args["oldid"], [str(probe.REVISION)])
        self.assertEqual(args["maxlag"], ["5"])

    def test_revision_title_and_api_fail_closed(self):
        for body in (response(title="Other"), response(revid=1),
                     b'{"error":{"code":"maxlag"}}',
                     b'{"warnings":{},"parse":{}}'):
            with self.assertRaises(ValueError):
                probe.diagnostic(body, TODAY)

    def test_count_only_and_delimiter_specific(self):
        result = probe.diagnostic(response(), TODAY)
        self.assertEqual([r["dailyTokenCounts"] for r in result["editions"]],
                         [[2]*4, [3]*4, [3]*4])
        self.assertEqual(result["distinctTokensAcrossEditions"], 4)
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["performanceVerified"])
        self.assertTrue(result["requiresEditorialReview"])
        self.assertEqual(result["approvalsProposed"], 0)
        self.assertNotIn("Example", json.dumps(result))
        self.assertNotIn("Comma, Band", json.dumps(result))

    def test_duplicate_wrong_day_and_cancellations_held(self):
        original = fixture()
        variants = [
            original.replace("jeudi 17 août 2023", "jeudi 18 août 2023", 1),
            original.replace("Édition 2024", "Édition 2023", 1),
            original.replace("Example Alpha, Example Beta", "<s>Example Alpha</s>, Example Beta", 1),
            original.replace("Example Alpha, Example Beta", "Example Alpha annulé, Example Beta", 1),
            original.replace("Example Alpha, Example Beta", "Example Alpha<ul><li>X</li></ul>", 1),
            original.replace("<li>jeudi 17", "<li hidden>jeudi 17", 1),
        ]
        for html in variants:
            with self.subTest(html=html[:40]), self.assertRaises(ValueError):
                probe.diagnostic(response(html), TODAY)

    def test_missing_edition_or_future_dates_held(self):
        with self.assertRaises(ValueError):
            probe.diagnostic(response(fixture().replace("Édition 2024", "Autre")), TODAY)
        with self.assertRaises(ValueError):
            probe.diagnostic(response(), dt.date(2024, 12, 1))

    def test_editorial_holds_counted_without_guessing(self):
        html = fixture().replace("Example Alpha, Example Beta", "Example (special set), Example Beta", 1)
        result = probe.diagnostic(response(html), TODAY)
        self.assertEqual(result["editions"][0]["possibleEditorialHolds"], 1)
        self.assertNotIn("special set", json.dumps(result))

    def test_redirect_held(self):
        with self.assertRaises(ValueError):
            probe.NoRedirect().redirect_request(None, None, 302, "", {}, "https://other.invalid/")
