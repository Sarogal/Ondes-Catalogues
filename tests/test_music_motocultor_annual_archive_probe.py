"""Synthetic offline guards; no real source names or export."""
import datetime as dt
import json
import unittest

from scripts import music_motocultor_annual_archive_probe as annual
from scripts import music_motocultor_archive_probe as pinned

TODAY = dt.date(2026, 12, 18)


def fixture():
    parts = ['<h2>Participations</h2>']
    for year in annual.YEARS:
        parts.append(f'<h3>Édition {year}<span class="mw-editsection">modifier</span></h3>')
        parts.append('<ul><li>Example Alpha, Example Beta, Example Gamma.'
                     '<sup class="reference">[1]</sup></li></ul>')
    parts.append('<h3>Édition 2020</h3><ul><li>Auraient dû jouer : Cancelled Example</li></ul>')
    parts.append('<h3>Édition 2021</h3><ul><li>Separate Event</li></ul>')
    parts.append('<h3>Édition 2023</h3><ul><li>Daily List Example</li></ul>')
    parts.append('<h2>Notes et références</h2><ul><li>Reference Example</li></ul>')
    return ''.join(parts)


def response(html=None, **changes):
    record = {"title": pinned.TITLE, "revid": pinned.REVISION, "text": html or fixture()}
    record.update(changes)
    return json.dumps({"parse": record}).encode()


class AnnualArchiveProbeTests(unittest.TestCase):
    def test_strict_scope_and_count_only(self):
        result = annual.diagnostic(response(), TODAY)
        self.assertEqual(tuple(r["year"] for r in result["editions"]), annual.YEARS)
        self.assertEqual(len(result["editions"]), 11)
        self.assertEqual(result["distinctPrimaryTokensAcrossEditions"], 3)
        self.assertTrue(all(r["primaryTokenCount"] == 3 for r in result["editions"]))
        self.assertEqual(result["excludedYears"], [2020, 2021])
        self.assertNotIn("Example", json.dumps(result))
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["performanceVerified"])
        self.assertFalse(result["editionDatesVerified"])
        self.assertTrue(result["requiresEditorialReview"])
        self.assertEqual(result["approvalsProposed"], 0)

    def test_cancellation_notes_not_counted_as_nominations(self):
        html = fixture().replace("</li></ul>", "</li><li>Other Band annulé, Replacement Name"
                                 "</li></ul><p>Un artiste a annulé.</p>", 1)
        result = annual.diagnostic(response(html), TODAY)
        first = result["editions"][0]
        self.assertEqual(first["primaryTokenCount"], 3)
        self.assertEqual(first["listItems"], 2)
        self.assertEqual(first["secondaryCancellationLists"], 1)
        self.assertEqual(first["cancellationParagraphs"], 1)
        self.assertTrue(first["requiresCancellationReview"])
        self.assertEqual(result["distinctPrimaryTokensAcrossEditions"], 3)

    def test_struck_and_hidden_primary_lists_held_independently(self):
        for html in (fixture().replace("Example Alpha", "<s>Example Alpha</s>", 1),
                     fixture().replace("<li>Example Alpha", "<li hidden>Example Alpha", 1),
                     fixture().replace("Example Alpha", "Example Alpha annulé", 1)):
            result = annual.diagnostic(response(html), TODAY)
            first = result["editions"][0]
            self.assertTrue(first["primaryListHeld"])
            self.assertTrue(first["requiresCancellationReview"])
            self.assertEqual(first["primaryTokenCount"], 0)
            self.assertEqual(result["editions"][1]["primaryTokenCount"], 3)

    def test_punctuation_and_conjunctions_counted_not_rewritten(self):
        html = fixture().replace("Example Alpha, Example Beta, Example Gamma.",
                                 "Example Alpha (special), Example Beta, et Example Gamma.", 1)
        result = annual.diagnostic(response(html), TODAY)
        self.assertEqual(result["editions"][0]["possibleEditorialHolds"], 2)
        self.assertNotIn("special", json.dumps(result))

    def test_pinned_revision_and_exact_headings(self):
        for body in (response(title="Other"), response(revid=1),
                     response(fixture().replace("Édition 2011", "Édition 2010", 1)),
                     response(fixture().replace("Édition 2022", "Édition 2020", 1)),
                     response(fixture().replace("<h3>Édition 2010", "<h3 hidden>Édition 2010", 1)),
                     b'{"error":{"code":"maxlag"}}'):
            with self.assertRaises(ValueError):
                annual.diagnostic(body, TODAY)

    def test_future_or_invalid_dates_and_nested_structure_held(self):
        with self.assertRaises(ValueError):
            annual.diagnostic(response(), dt.date(2022, 1, 1))
        with self.assertRaises(ValueError):
            annual.diagnostic(response(fixture().replace("Example Alpha",
                              "Example Alpha<ul><li>X</li></ul>", 1)), TODAY)
