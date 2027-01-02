"""Synthetic compact show schedules; no source access or publication."""
from datetime import date
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ptitesondes_private_puppet_sessions import (
    compact_puppet_sessions, compact_puppet_claim_count, independent_puppet_programme_hint,
    inspect_independent_puppet_programme,
)

TITLE = "Guignol au jardin"


def page(schedule=None, *, title=TITLE, audience="Tout public dès 3 ans.",
         format="Un spectacle de la compagnie. Marionnettistes : deux artistes.",
         venue="Théâtre Exemple", extra=""):
    if schedule is None:
        schedule = ("<h2>Février 2027 :</h2><p>10, 13, 14 à 15h30</p>"
                    "<p>16, 17, 18, 19 à 10h30 et 15h30</p><p>20 et 21 à 15h30</p>")
    return (f"<main><h1>{title}</h1><p>{audience}</p><p>{format}</p>"
            f"<p>{venue}</p>{schedule}{extra}</main>")


def structured(*nodes):
    return '<script type="application/ld+json">' + json.dumps(list(nodes)) + '</script>'


def node(**kwargs):
    return {"@type": "TheaterEvent", "name": TITLE,
            "startDate": "2027-02-10T15:30:00+01:00", **kwargs}


class CompactPuppetTests(unittest.TestCase):
    def test_structured_cancelled_without_end_holds_date_not_unrelated_day(self):
        html = page("<h2>Février 2027</h2><p>10 et 13 à 15h30</p>",
                    extra=structured(node(eventStatus="https://schema.org/EventCancelled")))
        hint, screen = inspect_independent_puppet_programme(html, date(2027, 1, 2))
        self.assertEqual(hint["exact_start_claims"], [{"date": "2027-02-13", "start_local": "15:30"}])
        self.assertEqual(screen["held_adverse_or_ambiguous_date_count"], 1)
        self.assertFalse(screen["publication_ready"])
        self.assertEqual(screen["public_writes"], 0)

    def test_rescheduled_unknown_original_date_holds_all(self):
        html = page(extra=structured(node(eventStatus={"@id": "https://schema.org/EventRescheduled"})))
        hint, screen = inspect_independent_puppet_programme(html, date(2027, 1, 2))
        self.assertIsNone(hint)
        self.assertEqual(screen["held_adverse_or_ambiguous_date_count"], 13)
        self.assertEqual(screen["title_hint"], TITLE)
        self.assertEqual(len(screen["private_held_start_claims"]), 13)
        self.assertEqual(screen["private_held_start_claims"][0]["status"],
                         "adverse_structured_status_requires_review")

    def test_unrelated_structured_cancellation_does_not_veto(self):
        html = page(extra=structured(node(name="Autre spectacle", eventStatus="EventCancelled")))
        hint, screen = inspect_independent_puppet_programme(html, date(2027, 1, 2))
        self.assertEqual(len(hint["exact_start_claims"]), 13)
        self.assertEqual(screen["held_adverse_or_ambiguous_date_count"], 0)

    def test_exact_structured_start_only_proposes_venue_and_organizer(self):
        source = node(location={"name": "Théâtre Exemple", "address": {
            "addressLocality": "Commune Exemple"}}, organizer={"name": "Compagnie Exemple"})
        html = page(extra=structured(source))
        hint, screen = inspect_independent_puppet_programme(html, date(2027, 1, 2))
        row = screen["private_session_claims"][0]
        self.assertEqual(row["status"], "same_page_structured_start_unverified")
        self.assertEqual(row["venue_claim"], "Théâtre Exemple")
        self.assertEqual(row["city_claim"], "Commune Exemple")
        self.assertEqual(row["organizer_claim"], "Compagnie Exemple")
        self.assertFalse(hint["location_verified"])
        self.assertFalse(screen["organizer_verified"])
        self.assertNotIn("end", row)
        other = node(location={"name": "Autre théâtre"})
        _, screen = inspect_independent_puppet_programme(
            page(extra=structured(source, other)), date(2027, 1, 2))
        row = screen["private_session_claims"][0]
        self.assertEqual(row["status"], "same_page_structured_identity_ambiguous")
        self.assertIsNone(row["venue_claim"])

    def test_adverse_duplicate_vetoes_positive_and_previous_start(self):
        html = page("<h2>Février 2027</h2><p>10 et 13 à 15h30</p>",
                    extra=structured(node(), node(
                        startDate="2027-02-13T15:30+01:00",
                        previousStartDate="2027-02-10T15:30+01:00",
                        eventStatus="EventRescheduled")))
        hint, screen = inspect_independent_puppet_programme(html, date(2027, 1, 2))
        self.assertIsNone(hint)
        self.assertEqual(screen["held_adverse_or_ambiguous_date_count"], 2)

    def test_cancellation_date_only_and_utc_day_boundary(self):
        html = page("<h2>Février 2027</h2><p>10 et 11 à 15h30</p>",
                    extra=structured(node(startDate="2027-02-11T00:30+01:00",
                                          eventStatus="EventCancelled")))
        hint, screen = inspect_independent_puppet_programme(html, date(2027, 1, 2))
        self.assertIsNone(hint)
        self.assertEqual(screen["held_adverse_or_ambiguous_date_count"], 2)
        html = page(extra=structured(node(startDate="2027-02-10", eventStatus="EventCancelled")))
        hint, screen = inspect_independent_puppet_programme(html, date(2027, 1, 2))
        self.assertEqual(screen["held_adverse_or_ambiguous_date_count"], 1)
        self.assertEqual(len(hint["exact_start_claims"]), 12)

    def test_independent_title_and_future_horizon(self):
        html = page("<h2>Janvier 2027</h2><p>1 à 15h</p>"
                    "<h2>Février 2027</h2><p>10 à 15h30</p>"
                    "<h2>Décembre 2027</h2><p>1 à 10h</p>",
                    title="Guignol à l’école")
        hint = independent_puppet_programme_hint(html, date(2027, 1, 2))
        self.assertEqual(hint["title_hint"], "Guignol à l’école")
        self.assertEqual(hint["exact_start_claims"],
                         [{"date": "2027-02-10", "start_local": "15:30"}])
        self.assertFalse(hint["location_verified"])
        self.assertFalse(hint["publisher_connected"])
        self.assertFalse(hint["publication_ready"])
        self.assertEqual(hint["public_writes"], 0)
        self.assertIsNone(independent_puppet_programme_hint(html, date(2028, 1, 1)))

    def test_independent_rejects_ambiguous_or_adult_pages(self):
        for html in (page(extra="<h1>Autre spectacle</h1>"),
                     page(audience="Réservé aux adultes."),
                     page(title="Exposition de marionnettes")):
            self.assertIsNone(independent_puppet_programme_hint(html, date(2027, 1, 2)))

    def test_explicit_days_and_multiple_times_only(self):
        proof = compact_puppet_sessions(page(), TITLE)
        rows = proof["exact_start_claims"]
        self.assertEqual(len(rows), 13)
        self.assertIn({"date": "2027-02-16", "start_local": "10:30"}, rows)
        self.assertIn({"date": "2027-02-16", "start_local": "15:30"}, rows)
        self.assertNotIn({"date": "2027-02-11", "start_local": "15:30"}, rows)
        self.assertFalse(proof["schedule_verified"])
        self.assertFalse(proof["publication_ready"])
        self.assertEqual(proof["public_writes"], 0)

    def test_multiple_months_and_line_breaks(self):
        html = page("<p>Février 2027 :<br>27 à 15h<br>28 à 10h</p>"
                    "<h3>Mars 2027</h3><p>3 à 14:30</p>")
        self.assertEqual(len(compact_puppet_sessions(html, TITLE)["exact_start_claims"]), 3)

    def test_no_ranges_or_recurring_opening_hours(self):
        for schedule in (
            "<h2>Février 2027</h2><p>Du 10 au 27 à 15h30</p>",
            "<h2>Février 2027</h2><p>Tous les mercredis à 15h30</p>",
            "<h2>Février</h2><p>10, 13 à 15h30</p>",
            "<h2>Février 2027</h2><p>31 à 15h30</p>",
            "<h2>Février 2027</h2><p>10 à 25h30</p>",
        ):
            with self.subTest(schedule=schedule):
                self.assertIsNone(compact_puppet_sessions(page(schedule), TITLE))

    def test_context_break_prevents_borrowed_hours(self):
        html = page("<h2>Février 2027</h2><p>Tarifs</p><p>10 à 15h30</p>")
        self.assertIsNone(compact_puppet_sessions(html, TITLE))

    def test_reject_workshop_adult_school_cancelled(self):
        for kwargs in (
            {"title": "Atelier de marionnettes"},
            {"audience": "Réservé aux adultes"},
            {"audience": "Tout public dès 3 ans. Réservé aux scolaires."},
            {"extra": "<p>Spectacle annulé.</p>"},
            {"format": "Une aventure au jardin."},
        ):
            with self.subTest(kwargs=kwargs):
                self.assertIsNone(compact_puppet_sessions(page(**kwargs), kwargs.get("title", TITLE)))

    def test_hidden_and_non_main_schedules_never_count(self):
        for code in (
            "<h2>Février 2027</h2><p hidden>10 à 15h30</p>",
            "<h2>Février 2027</h2><p style='display:none'>10 à 15h30</p>",
            "<footer><h2>Février 2027</h2><p>10 à 15h30</p></footer>",
            "<h2>Février 2027</h2><p>10 à 15h30</p><h1>Autre spectacle</h1>",
        ):
            self.assertIsNone(compact_puppet_sessions(page(code), TITLE))

    def test_private_rotation_exact_lead_and_start_only(self):
        lead = {"title": TITLE, "venue_unverified": "Théâtre Exemple"}
        slots = [{"begin": f"2027-02-{day}T{time}:00+01:00",
                  "end": f"2027-02-{day}T17:00:00+01:00"}
                 for day, time in (("16", "10:30"), ("16", "15:30"), ("11", "15:30"))]
        self.assertEqual(compact_puppet_claim_count(page(), lead, slots), 2)
        self.assertEqual(compact_puppet_claim_count(page(), dict(lead, venue_unverified="Autre salle"), slots), 0)
        self.assertEqual(compact_puppet_claim_count(page(), dict(lead, title="Autre spectacle"), slots), 0)
        self.assertEqual(compact_puppet_claim_count(page(), lead, slots * 2), 2)

    def test_explicit_weekdays_with_bounded_period_and_extra_show(self):
        html = page("<p>Dates et horaires : Mercredis à 14h30 du 6 au 27 janvier 2027 "
                    "+ Dimanche 31 janvier à 11h00</p>")
        rows = compact_puppet_sessions(html, TITLE)["exact_start_claims"]
        self.assertEqual(rows, [
            {"date": "2027-01-06", "start_local": "14:30"},
            {"date": "2027-01-13", "start_local": "14:30"},
            {"date": "2027-01-20", "start_local": "14:30"},
            {"date": "2027-01-27", "start_local": "14:30"},
            {"date": "2027-01-31", "start_local": "11:00"},
        ])

    def test_multiple_weekdays_multiple_clocks_cross_month(self):
        html = page("<h2>Représentations</h2><p>Les mercredis et samedis à 10h et 15h30 "
                    "du 30 janvier 2027 au 6 février 2027</p>")
        rows = compact_puppet_sessions(html, TITLE)["exact_start_claims"]
        self.assertEqual(len(rows), 6)
        self.assertIn({"date": "2027-02-03", "start_local": "15:30"}, rows)
        self.assertNotIn({"date": "2027-02-04", "start_local": "10:00"}, rows)

    def test_refuse_unlabelled_and_opening_hours(self):
        recurrence = "mercredis à 14h30 du 6 au 27 janvier 2027"
        for label in ("", "Horaires d’ouverture : ", "Ouverture de la billetterie : "):
            self.assertIsNone(compact_puppet_sessions(page(f"<p>{label}{recurrence}</p>"), TITLE))

    def test_refuse_undated_school_holidays_reverse_and_long_range(self):
        for recurrence in (
            "Tous les mercredis à 14h30 pendant les vacances scolaires",
            "Mercredis à 14h30 du 6 au 27 janvier",
            "Mercredi à 14h30 du 6 au 27 janvier 2027",
            "Mercredis à 14h30 du 27 au 6 janvier 2027",
            "Mercredis à 14h30 du 6 janvier 2027 au 28 avril 2027",
            "Mercredis à 14h30 du 6 au 27 janvier 2027 sauf le 13",
        ):
            self.assertIsNone(compact_puppet_sessions(
                page(f"<p>Dates et horaires : {recurrence}</p>"), TITLE))

    def test_refuse_unresolved_exception_or_contradictory_extra(self):
        base = "Dates et horaires : Mercredis à 14h30 du 6 au 27 janvier 2027"
        for suffix in (" + lundi 31 janvier à 11h", " + dimanche 31 janvier à 11h + autre",
                       " + dimanche 7 février à 11h", " + dimanche 31 janvier 2099 à 11h"):
            self.assertIsNone(compact_puppet_sessions(page(f"<p>{base}{suffix}</p>"), TITLE))
        self.assertIsNone(compact_puppet_sessions(
            page(f"<p>{base}</p>", extra="<p>Relâche le 13 janvier.</p>"), TITLE))

    def test_recurrence_does_not_duplicate_explicit_schedule(self):
        html = page("<h2>Janvier 2027</h2><p>6 à 14h30</p>"
                    "<p>Dates et horaires : Mercredis à 14h30 du 6 au 27 janvier 2027</p>")
        self.assertIsNone(compact_puppet_sessions(html, TITLE))

    def test_duplicate_or_multiple_titles_rejected(self):
        html = page("<h2>Février 2027</h2><p>10 à 15h30</p><p>10 à 15h30</p>")
        self.assertIsNone(compact_puppet_sessions(html, TITLE))


if __name__ == "__main__":
    unittest.main()
