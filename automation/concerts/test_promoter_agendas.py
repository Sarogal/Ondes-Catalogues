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


    def test_explicit_dated_paragraph_recovers_support_names_beneath_single_title(self):
        row = p.read_index(index(card(title="Example", date="17/03/2027",
                                     place="Rock School Test - Paris")), TODAY)["rows"][0]
        html = detail(title="Example", venue="ROCK SCHOOL TEST").replace(
            "Metal bio", "<p>Example&nbsp;+ Support A + Support B en concert le "
            "mercredi 17 mars 2027 à la Rockschool Test</p><p>Example est un groupe de metal.</p>")
        r = p.review_detail(html, row)
        self.assertEqual(r["issues"], [])
        self.assertEqual(r["explicitDescriptionBillHints"], ["Example", "Support A", "Support B"])
        self.assertFalse(r["fullBillVerified"])
        self.assertFalse(r["publicationAllowed"])

    def test_explicit_single_name_requires_separate_musical_act_description(self):
        row = p.read_index(index(card(title="Example")), TODAY)["rows"][0]
        html = detail(title="Example").replace("Metal bio",
            "<p>Example en concert le mercredi 17 mars 2027 à Petit Bain</p>")
        self.assertNotIn("explicitDescriptionBillHints", p.review_detail(html, row))
        html = html.replace("</p>", "</p><p>Example est un groupe de rock.</p>", 1)
        self.assertEqual(p.review_detail(html, row)["explicitDescriptionBillHints"], ["Example"])

    def test_description_date_weekday_venue_and_bill_conflicts_hold(self):
        row = p.read_index(index(card(title="Example")), TODAY)["rows"][0]
        body = "Example + Other en concert le mercredi 17 mars 2027 à Petit Bain"
        for altered, reason in (
                (body.replace("mercredi", "jeudi"), "DESCRIPTION_BILL_DATE_DIFFERENT"),
                (body.replace("17 mars", "18 mars"), "DESCRIPTION_BILL_DATE_DIFFERENT"),
                (body.replace("Petit Bain", "Autre Salle"), "DESCRIPTION_BILL_PLACE_DIFFERENT"),
                (body.replace("Example + Other", "Unrelated + Other"), "DESCRIPTION_BILL_DIFFERENT"),
                (body.replace("Other", "TBA"), "DESCRIPTION_BILL_AMBIGUOUS")):
            with self.subTest(altered=altered):
                html = detail(title="Example").replace("Metal bio", "<p>"+altered+"</p>")
                r = p.review_detail(html, row)
                self.assertIn(reason, r["issues"])
                self.assertNotIn("explicitDescriptionBillHints", r)

    def test_biography_and_hidden_paragraph_never_supply_extra_artist_names(self):
        row = p.read_index(index(card(title="Example")), TODAY)["rows"][0]
        html = detail(title="Example").replace("Metal bio",
            "<p>Other est un groupe de rock.</p>"
            "<p hidden>Example + Other en concert le mercredi 17 mars 2027 à Petit Bain</p>")
        self.assertNotIn("explicitDescriptionBillHints", p.review_detail(html, row))

    def test_multiartist_heading_must_match_explicit_paragraph_in_full(self):
        row = p.read_index(index(card(title="Example + Support Band")), TODAY)["rows"][0]
        html = detail(title="Example + Support Band").replace("Metal bio",
            "<p>Example + Support Band + Other en concert le mercredi 17 mars 2027 à Petit Bain</p>")
        r = p.review_detail(html, row)
        self.assertIn("DESCRIPTION_BILL_DIFFERENT", r["issues"])
        self.assertNotIn("explicitDescriptionBillHints", r)

    def test_multiple_announcement_paragraphs_not_merged(self):
        row = p.read_index(index(card(title="Example")), TODAY)["rows"][0]
        html = detail(title="Example").replace("Metal bio",
            "<p>Example + Other en concert le mercredi 17 mars 2027 à Petit Bain</p>"
            "<p>Example + Another en concert le mercredi 17 mars 2027 à Petit Bain</p>")
        self.assertEqual(p.review_detail(html, row)["issues"], ["DESCRIPTION_BILL_AMBIGUOUS"])

    def test_featured_artist_abbreviation_held(self):
        row = p.read_index(index(card(title="Example")), TODAY)["rows"][0]
        html = detail(title="Example").replace("Metal bio",
            "<p>Example ft. Guest + Other en concert le mercredi 17 mars 2027 à Petit Bain</p>")
        r = p.review_detail(html, row)
        self.assertIn("DESCRIPTION_BILL_AMBIGUOUS", r["issues"])
        self.assertNotIn("explicitDescriptionBillHints", r)
