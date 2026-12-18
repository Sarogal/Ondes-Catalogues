"""Synthetic fixtures mirror the dated Machine concert index and event header."""
import datetime as dt
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import machine_moulin_rouge_review as p

TODAY = dt.date(2026, 12, 18)
URL = "https://www.lamachinedumoulinrouge.com/evenement/alpha-beta/"
SOURCE = {"id": p.SOURCE_ID, "url": p.AGENDA, "name": "La Machine du Moulin Rouge",
          "city": "Paris", "department": "75", "priority": "P2",
          "publish_automatically": False}
TITLE = "ALPHA + BETA + GAMMA"
TAGS = "post-123 evenement type-evenement status-publish has-post-thumbnail hentry lieu-central typevt-concert"
DATE = '<div id="dateagenda"><time datetime="2027-01-24T19:00:00+00:00">Dim 24/01</time></div>'
KIND = '<div id="tyevtagenda"><span>Concert</span></div>'
HEAD = '<div id="headevtagenda">' + DATE + KIND + '</div>'


def card(url=URL, title=TITLE, tags=TAGS):
    return ('<article class="evenement-item ' + tags + '"><a href="' + url +
            '" class="lkagenavt"><div id="contevtagenda">' + HEAD +
            '<h2 class="titevtagenda">' + title +
            '</h2><div id="suitinfo"><div id="lieuevtagenda"><span>Central</span></div>'
            '</div></div></a></article>')


def index(*cards):
    return '<div id="alm-evenements-container">' + "".join(cards) + '</div>'


def detail(title=TITLE, labels=("ALPHA", "BETA", "GAMMA")):
    actors = "".join('<div class="unartiste"><div id="headartiste"><h2 class="nomartiste">'
                     '<span>' + name + '</span></h2></div></div>' for name in labels)
    return ('<article class="' + TAGS + '"><header class="entry-header">'
            '<div id="wrapheaderevt"><div id="leftheaderevt">' + HEAD +
            '<h1 class="entry-title">' + title +
            '</h1><div id="headevtagenda" class="suiteinfosag"><div id="dateagenda">'
            '<span>Central</span></div><div id="tyevtagenda">19H00 — 22H30</div></div>'
            '</div></div></header><div class="entry-content"><div id="lesartistes">' +
            actors + '</div></div></article>')


class MachineReviewTests(unittest.TestCase):
    def test_index_dated_named_bill_keeps_private_review_boundary(self):
        rows = p.index_candidates(index(card()), p.AGENDA, SOURCE, TODAY)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["date"], "2027-01-24")
        self.assertEqual(row["leadArtist"], TITLE)
        self.assertEqual(row["venue"], SOURCE["name"])
        self.assertEqual(row["classification"], [])
        self.assertFalse(row["officialDetailFound"])
        self.assertFalse(row["publicationAllowed"])
        self.assertTrue(row["genreToConfirm"])
        self.assertIsNone(row["localTime"])
        self.assertTrue(row["coordinatesToVerify"])

    def test_detail_corroborates_same_identity_only(self):
        row = p.index_candidates(index(card()), p.AGENDA, SOURCE, TODAY)[0]
        found = p.detail_candidate(detail(), URL, SOURCE, TODAY)
        merged = p.reconcile(row, found)
        self.assertEqual(merged["candidateId"], row["candidateId"])
        self.assertTrue(merged["officialDetailFound"])
        self.assertEqual(merged["structuredPerformerProof"], "missing_review_only")
        self.assertFalse(merged["publicationAllowed"])
        differing = p.detail_candidate(detail("ALPHA + BETA", ("ALPHA", "BETA")), URL, SOURCE, TODAY)
        conflict = p.reconcile(row, differing)
        self.assertTrue(conflict["visibleBillConflict"])
        self.assertEqual(conflict["leadArtist"], TITLE)
        self.assertFalse(conflict["officialDetailFound"])

    def test_support_placeholder_never_an_artist(self):
        title = TITLE + " + GUEST"
        row = p.index_candidates(index(card(title=title)), p.AGENDA, SOURCE, TODAY)[0]
        self.assertEqual(row["leadArtist"], TITLE)
        self.assertEqual(row["unannouncedSupportLabel"], "GUEST")
        self.assertTrue(p.detail_candidate(detail(title), URL, SOURCE, TODAY)["officialDetailFound"])

    def test_conflicting_dates_types_room_and_cancellations(self):
        for html in (index(card()).replace("Dim 24/01", "Lun 24/01"),
                     index(card()).replace("Dim 24/01", "Dim 25/01"),
                     index(card()).replace("2027-01-24", "2027-02-24"),
                     index(card()).replace("2027-01-24", "2027-02-30"),
                     index(card(tags=TAGS.replace("typevt-concert", "typevt-club"))),
                     index(card()).replace("<span>Concert</span>", "<span>Club</span>"),
                     index(card()).replace("<span>Central</span>", "<span>Other</span>"),
                     index(card(title=TITLE + " annulé"))):
            self.assertEqual(p.index_candidates(html, p.AGENDA, SOURCE, TODAY), [])
        self.assertEqual(p.index_candidates(index(card()), p.AGENDA, SOURCE, dt.date(2027, 1, 25)), [])

    def test_detail_incomplete_or_hidden_artist_or_wrong_session(self):
        for html in (detail(labels=("ALPHA", "BETA")),
                     detail().replace("<span>GAMMA</span>", "<span hidden>GAMMA</span>"),
                     detail().replace("Dim 24/01", "Lun 24/01"),
                     detail().replace("typevt-concert", "typevt-club"),
                     detail().replace("<span>Central</span>", "<span>Other</span>")):
            self.assertIsNone(p.detail_candidate(html, URL, SOURCE, TODAY))

    def test_scope_and_conflicting_duplicate_cards(self):
        self.assertEqual(p.index_candidates(index(card(), card(title="OTHER")), p.AGENDA, SOURCE, TODAY), [])
        self.assertEqual(len(p.index_candidates(index(card(), card()), p.AGENDA, SOURCE, TODAY)), 1)
        self.assertEqual(p.index_candidates(index(card()), p.AGENDA, dict(SOURCE, publish_automatically=True), TODAY), [])
        self.assertIsNone(p.detail_candidate(detail(), URL.replace("www.lamachinedumoulinrouge.com", "elsewhere.example"), SOURCE, TODAY))
        self.assertEqual(p.detail_links([p.AGENDA, URL, URL.rstrip("/"), URL+"?x=1",
                                         URL.replace("/evenement/", "/blog/")]), [URL])

    def test_scanner_reuses_index_and_uses_at_most_three_detail_probes(self):
        import discover
        urls = [URL.replace("alpha-beta", "show-" + str(i)) for i in range(5)]
        listing = index(*(card(url) for url in urls)) + '<a href="/agenda/">Menu</a>'
        calls = []
        def fetch(url, *args, **kwargs):
            calls.append(url)
            return (listing if url == p.AGENDA else detail()), url
        report = []
        with patch.object(discover, "download", side_effect=fetch), \
                patch.object(discover, "robots_allow", return_value=True):
            rows = discover.scan_venues({"venues": [SOURCE]}, set(), TODAY, report)
        self.assertEqual(calls[0], p.AGENDA)
        self.assertEqual(len(calls), 4)
        self.assertEqual(len(set(calls)), 4)
        self.assertEqual(len(rows), 5)
        self.assertEqual(sum(r["officialDetailFound"] for r in rows), 3)
        self.assertTrue(all(not r["publicationAllowed"] for r in rows))
        self.assertEqual(report[0]["eventDetailPagesFetched"], 3)
        self.assertEqual(report[0]["machineIndexLeads"], 5)


if __name__ == "__main__":
    unittest.main()
