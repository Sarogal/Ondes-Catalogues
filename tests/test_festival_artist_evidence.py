"""Bulk festival metadata is useful research, never automatic publication."""
import copy
import unittest

from automation.concerts import festival_artist_evidence as evidence
from test_music_editorial_profiles import archive, read, seed, TODAY, ENC, FEST

PATH = "reviews/grossesondes-music-festival-artist-evidence.json"
URL = "https://www.motocultor-festival.com/laffiche-finale-de-ledition-2025/"


def inputs():
    a = archive()
    a[evidence.FIELD] = read(PATH)
    return a


class FestivalArtistEvidence(unittest.TestCase):
    def test_bulk_registry_and_archived_edition_exact_binding(self):
        a = inputs()
        rows = evidence.validate(a[evidence.FIELD], TODAY)
        self.assertGreaterEqual(len(rows), 49)
        report = seed.build(ENC, FEST, TODAY, archive=a)
        self.assertGreaterEqual(report["counts"]["festivalNamesWithOfficialFestivalGenre"], 42)
        self.assertEqual(report["counts"]["editoriallyIncludedFestivalNames"], 1886)
        names = report["festivalNames"]
        benediction = names[seed.stable_name_key("Benediction")]
        self.assertEqual(benediction[evidence.FIELD][0]["genreLabel"], "Death Metal")
        self.assertEqual(benediction[evidence.FIELD][0]["countryLabel"], "ANGLETERRE")
        self.assertTrue(benediction["futureConcertResearchEnabled"])
        for row in names.values():
            self.assertFalse(row["identityAuthenticated"])
            self.assertFalse(row["genreAuthenticated"])
            self.assertFalse(row["concertVerified"])
            self.assertFalse(row["publicationAllowed"])
        self.assertEqual(report["approvalsProposed"], 0)

    def test_parser_adjacent_entries_and_country_hyphens(self):
        rows = evidence.parse_motocultor_announcement(
            "EXAMPLE ONE (PAYS-BAS – Doom / Heavy) EXAMPLE TWO (FRANCE- Punk)",
            source_url=URL, edition_year=2025, today=TODAY)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["genreLabel"], "Doom / Heavy")
        self.assertEqual(rows[0]["countryLabel"], "PAYS-BAS")
        self.assertEqual(rows[1]["artistName"], "EXAMPLE TWO")
        with self.assertRaises(ValueError):
            evidence.parse_motocultor_announcement(
                "EXAMPLE (FRANCE – Punk) extra text",
                source_url=URL, edition_year=2025, today=TODAY)

    def test_fetched_html_extracts_counted_group_paragraph_only(self):
        html = ("<p>Bienvenue, 2 nouveaux groupes au Festival 2025 !</p>"
                "<p><strong>EXAMPLE ONE</strong> (FRANCE – Punk) "
                "– <a>EXAMPLE TWO</a>&nbsp;(USA – Metal)</p>"
                "<p>Jeudi : UNRELATED – OTHER</p>")
        rows = evidence.parse_motocultor_html(html, source_url=URL,
                                             edition_year=2025, today=TODAY)
        self.assertEqual([r["artistName"] for r in rows], ["EXAMPLE ONE", "EXAMPLE TWO"])
        with self.assertRaises(ValueError):
            evidence.parse_motocultor_html(html.replace("2 nouveaux", "3 nouveaux"),
                source_url=URL, edition_year=2025, today=TODAY)

    def test_wrong_edition_and_wrong_name_not_attached(self):
        a = inputs()
        row = dict(a[evidence.FIELD]["observations"][0], artistName="Benediction",
                   editionYear=2000)
        a[evidence.FIELD]["observations"] = [row]
        self.assertEqual(evidence.matched(a, TODAY), {})
        row["editionYear"] = 2025
        row["artistName"] = "Benediction Tribute"
        self.assertEqual(evidence.matched(a, TODAY), {})

    def test_source_domain_and_duplicate_refused(self):
        a = inputs()
        row = a[evidence.FIELD]["observations"][0]
        for bad in ("https://motocultor-festival.com.evil.example/news",
                    "https://evil.example/official", "http://www.motocultor-festival.com/news"):
            with self.assertRaises(ValueError):
                evidence.validate_row(dict(row, sourceUrl=bad), TODAY)
        with self.assertRaises(ValueError):
            evidence.validate({"schema": evidence.SCHEMA, "observations": [row, row]}, TODAY)

    def test_preserve_manual_and_source_metadata_during_other_cycles(self):
        a = inputs()
        ident = seed.stable_name_key("Benediction")
        first = seed.build(ENC, FEST, TODAY, archive=a)
        row = first["festivalNames"][ident]
        for current in (None, archive()):
            result = seed.build(ENC, FEST, TODAY, archive=current, prior=first)
            self.assertEqual(result["festivalNames"][ident][evidence.FIELD], row[evidence.FIELD])
        for name_id, profile in a["manualEditorialProfiles"]["profiles"].items():
            self.assertEqual(first["festivalNames"][name_id]["manualProfile"], profile)

    def test_logo_reference_is_only_metadata(self):
        a = inputs()
        row = next(r for r in a[evidence.FIELD]["observations"]
                   if r["artistName"] == "BENEDICTION")
        row["logoUrls"] = ["https://example.org/explicit-artist-logo.png"]
        result = seed.build(ENC, FEST, TODAY, archive=a)
        band = result["festivalNames"][seed.stable_name_key("Benediction")]
        self.assertEqual(band[evidence.FIELD][0]["logoUrls"], row["logoUrls"])
        self.assertFalse(band["publicationAllowed"])
        self.assertFalse(band["identityAuthenticated"])
        self.assertEqual(result["counts"]["festivalNamesWithOfficialFestivalLogoHints"], 1)
        old = copy.deepcopy(result)
        old["festivalNames"][seed.stable_name_key("Benediction")][evidence.FIELD][0]["editionYear"] = 2000
        with self.assertRaises(ValueError):
            seed.build(ENC, FEST, TODAY, prior=old)

if __name__ == "__main__":
    unittest.main()
