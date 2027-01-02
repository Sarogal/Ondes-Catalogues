"""Offline discovery regressions for immersive family outings, issue #1807."""
import unittest
from ptitesondes_family_activity_classification import (
    ACTIVITY_PATTERNS, propose_family_activity, immersive_primary_title,
)
from ptitesondes_family_national_scope import FAMILY_TYPES


class ImmersiveDiscoveryTests(unittest.TestCase):
    def test_six_official_editions_as_editorial_fixtures(self):
        # Official dates and venues recorded in issue #1807. The generic
        # title and family cue are editorial test inputs, not schedule proof.
        for city in ("Paris", "Montpellier", "Limoges", "Caen", "Poitiers", "Rennes"):
            with self.subTest(city=city):
                result = propose_family_activity(
                    "L’Odyssée Lumineuse – " + city,
                    "Un parcours de lumières féeriques pour petits et grands.")
                self.assertEqual(result["category_proposal"], "parcours-immersif")
                self.assertEqual(result["category_label_proposal"],
                                 FAMILY_TYPES["parcours-immersif"][0])
                self.assertFalse(result["publication_ready"])
                self.assertTrue(result["requires_independent_event_proof"])
                self.assertEqual(result["public_writes"], 0)

    def test_generic_formats_not_organizer_whitelist(self):
        for title in ("Festival des lanternes", "Forêt illuminée",
                      "Parcours de lumières", "Exposition immersive",
                      "Spectacle de lumières", "Balade lumineuse"):
            with self.subTest(title=title):
                self.assertEqual(propose_family_activity(
                    title, "Une sortie pour toute la famille."
                )["category_proposal"], "parcours-immersif")

    def test_unrelated_or_adult_only_events_not_immersive(self):
        for title, description in (
            ("Atelier de fabrication – festival des lanternes", "Pour enfants"),
            ("Forum de quartier", "Parcours lumineux pour les familles"),
            ("Exposition immersive", "Réservé aux adultes"),
            ("Exposition immersive", "Familles. Interdit aux moins de 18 ans."),
            ("Parcours lumineux", "Horaires et tarifs"),
            ("Parc de loisirs", "Une visite en famille avec un parcours lumineux"),
            ("Concert lumineux pour enfants", "Pour toute la famille"),
        ):
            with self.subTest(title=title):
                self.assertNotEqual(propose_family_activity(title, description)
                                    ["category_proposal"], "parcours-immersif")

    def test_primary_format_detected_even_without_audience(self):
        self.assertTrue(immersive_primary_title("Parcours lumineux"))
        self.assertFalse(immersive_primary_title("Concert pour enfants"))
        self.assertFalse(immersive_primary_title("Atelier festival des lanternes"))

    def test_proposal_cannot_enlarge_publisher_allowlist(self):
        self.assertEqual(set(ACTIVITY_PATTERNS),
                         {"lecture-jeunesse", "spectacle-jeunesse"})
        self.assertNotIn("parcours-immersif", ACTIVITY_PATTERNS)

    def test_named_puppetry_performance_without_generic_show_label(self):
        for title, description in (
            ("Guignol et la lune", "Représentation de Guignol pour les enfants."),
            ("Représentations de marionnettes", "Pour les familles."),
            ("Marionnettes au jardin", "Représentation de marionnettes dès 3 ans."),
        ):
            with self.subTest(title=title):
                result = propose_family_activity(title, description)
                self.assertEqual(result["category_proposal"], "spectacle-jeunesse")
                self.assertFalse(result["publication_ready"])
                self.assertEqual(result["public_writes"], 0)

    def test_character_or_location_is_not_a_puppetry_show(self):
        for title, description in (
            ("Guignol", "Boutique de marionnettes pour enfants."),
            ("Atelier de Guignol", "Fabrication de marionnettes pour enfants."),
            ("Exposition Guignol", "Représentation de Guignol pour les familles."),
            ("Guignol", "Représentation de Guignol réservée aux adultes."),
            ("Guignol", "Représentation de Guignol."),
        ):
            with self.subTest(title=title):
                self.assertIsNone(propose_family_activity(title, description)
                                  ["category_proposal"])

    def test_existing_formats_stay_recognized(self):
        for title, expected in (
            ("Lecture à voix haute pour enfants", "lecture-jeunesse"),
            ("Spectacle de marionnettes pour enfants", "spectacle-jeunesse"),
        ):
            self.assertEqual(propose_family_activity(title, "")["category_proposal"],
                             expected)


if __name__ == "__main__":
    unittest.main()
