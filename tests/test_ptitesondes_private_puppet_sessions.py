"""Synthetic compact show schedules; no source access or publication."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ptitesondes_private_puppet_sessions import compact_puppet_sessions, compact_puppet_claim_count

TITLE = "Guignol au jardin"


def page(schedule=None, *, title=TITLE, audience="Tout public dès 3 ans.",
         format="Un spectacle de la compagnie. Marionnettistes : deux artistes.",
         venue="Théâtre Exemple", extra=""):
    if schedule is None:
        schedule = ("<h2>Février 2027 :</h2><p>10, 13, 14 à 15h30</p>"
                    "<p>16, 17, 18, 19 à 10h30 et 15h30</p><p>20 et 21 à 15h30</p>")
    return (f"<main><h1>{title}</h1><p>{audience}</p><p>{format}</p>"
            f"<p>{venue}</p>{schedule}{extra}</main>")


class CompactPuppetTests(unittest.TestCase):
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

    def test_duplicate_or_multiple_titles_rejected(self):
        html = page("<h2>Février 2027</h2><p>10 à 15h30</p><p>10 à 15h30</p>")
        self.assertIsNone(compact_puppet_sessions(html, TITLE))


if __name__ == "__main__":
    unittest.main()
