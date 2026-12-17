"""Synthetic fixtures matching the observed producer HTML contract."""
import datetime as dt
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import promoter_agendas as p

TODAY = dt.date(2026, 12, 17)
URL = p.BASE + "example/"


def card(title="Example + Support", date="17/03/2027", place="Petit Bain - PARIS", url=URL):
    return ('<div class="col-12 col-md-3"><a href="'+url+'"><img alt="" src="/image.jpg"/></a>'
            '<a class="notranslate" href="'+url+'">'+title+'</a><p>'+date+'</p><p>'+place+'</p></div>')


def index(*cards):
    return '<main><div class="wpgb-content-1 row">'+''.join(cards)+'</div></main>'


def detail(title="Example + Support", day="17.03.2027", city="PARIS", venue="PETIT BAIN"):
    return ('<main><div class="base-event"><h1 class="base-event-title">'+title+'</h1>'
            '<div class="base-event-date">'+day+'</div><div class="base-event-city">'+city+'</div>'
            '<div class="base-event-hall">'+venue+'</div><div class="base-event-description">Metal bio</div>'
            '</div></main>')


class PromoterAgendaTests(unittest.TestCase):
    def test_scoped_index_keeps_city_and_date_not_promoter_address(self):
        r = p.read_index(index(card(), card("Another", "18/03/2027", "Hall - Cenon",
                                            p.BASE+"another/")), TODAY)
        self.assertEqual(r["totalCards"], 2)
        self.assertEqual(r["rows"][0]["cityHint"], "PARIS")
        self.assertEqual(r["rows"][1]["cityHint"], "Cenon")
        self.assertEqual(r["rows"][0]["date"], "2027-03-17")
        self.assertTrue(all(x["genreToConfirm"] and not x["publicationAllowed"] for x in r["rows"]))

    def test_unsafe_ambiguous_or_hidden_card_is_not_admitted(self):
        r = p.read_index(index(card(url="https://else.example/concerts/example/"),
                               card(url=URL+"?token=abc"), card(date="30/02/2027"),
                               '<div hidden>'+card("Invisible")+'</div>'), TODAY)
        self.assertEqual(r["rows"], [])
        self.assertEqual(r["heldCards"], 3)
        with self.assertRaises(ValueError):
            p.read_index("<main>"+card()+"</main>", TODAY)

    def test_repeated_url_does_not_merge_two_sessions(self):
        r = p.read_index(index(card(), card(date="18/03/2027")), TODAY)
        self.assertEqual(r["heldCards"], 2)
        self.assertEqual(r["rows"], [])

    def test_dotted_detail_dates_and_full_roster_conflict(self):
        row = p.read_index(index(card()), TODAY)["rows"][0]
        self.assertEqual(p.review_detail(detail(), row)["issues"], [])
        result = p.review_detail(detail(title="Example"), row)
        self.assertEqual(result["issues"], ["INDEX_DETAIL_BILL_DIFFERENT"])
        self.assertFalse(result["publicationAllowed"])
        self.assertTrue(result["genreToConfirm"])

    def test_reschedule_and_location_conflict_not_suppressed(self):
        row = p.read_index(index(card("[CHANGEMENT DE DATE] Example")), TODAY)["rows"][0]
        result = p.review_detail(detail("Example", "18.03.2027", "Montreuil"), row)
        self.assertEqual(set(result["issues"]), {"INDEX_DETAIL_DATE_DIFFERENT",
                         "INDEX_DETAIL_PLACE_DIFFERENT", "SENSITIVE_DATE_OR_STATUS_REVIEW"})

    def test_coverage_exact_partial_conflicting_and_private(self):
        row = p.read_index(index(card()), TODAY)
        catalogue = {"schemaVersion": 1, "artists": [{"id":"a","name":"Example"}],
                     "venues":[{"id":"v","name":"Le Petit Bain","city":"Paris"},
                               {"id":"w","name":"Petit Bain","city":"Other"}],
                     "events":[{"id":"exact","date":"2027-03-17","title":"Example + Support","artistIds":["a"],"venueId":"v"},
                               {"id":"partial","date":"2027-03-17","title":"Example","artistIds":["a"],"venueId":"v"},
                               {"id":"conflict","date":"2027-03-17","title":"Example","artistIds":["a"],"venueId":"w"}]}
        registry = {"items":{"x":{"status":"pending_review","candidate":{"date":"2027-03-17",
                    "venue":"Petit Bain","city":"Paris","name":"Example + Support","reviewBucket":"genre_unknown"}}}}
        result = p.coverage(row, catalogue, registry)["rows"][0]
        self.assertEqual(result["exactCatalogueTitleHints"], ["exact"])
        self.assertEqual(result["headlinerOnlyHints"], ["partial"])
        self.assertEqual(result["cityConflictHints"], ["conflict"])
        self.assertEqual(result["privateReviewHints"], [{"status":"pending_review","bucket":"genre_unknown","cityDiffers":False}])
