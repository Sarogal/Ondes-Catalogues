"""Offline date-range research; no conversion into individual sessions."""
from datetime import date
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ptitesondes_immersive_period_research import immersive_period_hint

TODAY = date(2027, 1, 1)


def page(period, title="Parcours lumineux", detail="Pour petits et grands."):
    return "<html><title>" + title + "</title><body><h1>" + title + "</h1><p>" + detail + "</p><p>" + period + "</p></body></html>"


class ImmersivePeriodResearchTests(unittest.TestCase):
    def test_six_edition_reference_periods(self):
        for city, period, start, end in (
            ("Paris", "Du 14/11/2026 au 24/01/2027", "2026-11-14", "2027-01-24"),
            ("Montpellier", "Du 11 décembre 2026 au 10 janvier 2027", "2026-12-11", "2027-01-10"),
            ("Limoges", "Du 11/12/2026 au 09/01/2027", "2026-12-11", "2027-01-09"),
            ("Caen", "Du 12 février 2027 au 7 mars 2027", "2027-02-12", "2027-03-07"),
            ("Poitiers", "Du 05/02/2027 au 28/02/2027", "2027-02-05", "2027-02-28"),
            ("Rennes", "Du 5 fév. 2027 au 7 mars 2027", "2027-02-05", "2027-03-07"),
        ):
            with self.subTest(city=city):
                hint = immersive_period_hint(page(period, "L’Odyssée lumineuse – " + city), TODAY)
                self.assertEqual(hint["date_start_claim"], start)
                self.assertEqual(hint["date_end_claim"], end)
                self.assertFalse(hint["schedule_verified"])
                self.assertFalse(hint["publication_ready"])
                self.assertNotIn("sessions", hint)

    def test_multiple_city_ranges_held_and_duplicate_format_deduped(self):
        a = "Du 11 décembre 2026 au 10 janvier 2027"
        same = "Du 11/12/2026 au 10/01/2027"
        self.assertIsNotNone(immersive_period_hint(page(a + " " + same), TODAY))
        self.assertIsNone(immersive_period_hint(page(a + " Du 5 février 2027 au 7 mars 2027"), TODAY))

    def test_expired_invalid_inferred_or_one_day_held(self):
        for period in ("Du 1 décembre 2026 au 30 décembre 2026",
                       "Du 30 février 2027 au 5 mars 2027",
                       "Du 14 novembre au 24 janvier 2027",
                       "Du 5 février 2027 au 5 février 2027",
                       "Du 7 mars 2027 au 5 février 2027"):
            self.assertIsNone(immersive_period_hint(page(period), TODAY))

    def test_adult_unrelated_or_cancelled_held(self):
        period = "Du 5 février 2027 au 7 mars 2027"
        for title, detail in (("Exposition immersive", "Réservé aux adultes"),
                              ("Parcours lumineux", "Petits et grands. Événement annulé"),
                              ("Atelier peinture", "Pour toute la famille"),
                              ("Parcours lumineux", "Horaires et tarifs")):
            self.assertIsNone(immersive_period_hint(page(period, title, detail), TODAY))

    def test_no_script_only_dates(self):
        self.assertIsNone(immersive_period_hint(page("<script>Du 5 février 2027 au 7 mars 2027</script>"), TODAY))

if __name__ == "__main__":
    unittest.main()
