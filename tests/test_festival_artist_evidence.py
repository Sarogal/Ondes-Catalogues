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


    def test_motocultor_2026_selective_archive_admission_and_metadata(self):
        import datetime as dt
        from automation.concerts import music_specialized_archive_admissions as registry
        from automation.concerts import music_editorial_profiles as editorial
        from automation.concerts.music_admission_authority import build
        from test_music_specialized_archive_admissions import active

        day = dt.date(2026, 12, 30)
        a = inputs()
        original = copy.deepcopy(a)
        row = next(r for r in read("docs/grossesondes/festival-history.json")["knownFestivals"]
                   if r.get("slug") == "motocultor-festival" and r.get("startDate") == "2026-08-13")
        snapshot = copy.deepcopy(row)
        a["knownFestivals"].append(row)
        previous = editorial.membership(original, day)
        selected = dict(registry.reviewed_baseline_observations(a, day))
        self.assertEqual(len(selected), 26)
        self.assertTrue(set(selected) <= set(row["lineup"]))
        self.assertTrue({"Vader", "Celkilt x Bagad Ar Meilhoù Glaz Quimper",
                         "Svinkels Family & Friends"}.isdisjoint(selected))
        self.assertTrue(all(not o["performanceVerified"] for o in selected.values()))
        for altered in (dict(row, lineup=row["lineup"] + ["Injected artist"]),
                        dict(row, source="https://www.motocultor-festival.com/unreviewed/"),
                        dict(row, cancelled=True), dict(row, notes="changed")):
            rejected = {"schema": 2, "knownFestivals": [altered]}
            self.assertEqual(list(registry.reviewed_baseline_observations(rejected, day)), [])
            self.assertEqual(editorial.membership(rejected, day), {})
        self.assertEqual(list(registry.reviewed_baseline_observations(a, dt.date(2026, 8, 16))), [])
        admitted = editorial.membership(a, day)
        self.assertEqual(set(admitted), set(previous) | {seed.stable_name_key(n) for n in selected})
        report = seed.build(ENC, FEST, day, archive=a, prior=seed.build(ENC, FEST, day, archive=original))
        facts = evidence.matched(a, day)
        enriched = {key for key, observations in facts.items()
                    if any(o["editionYear"] == 2026 for o in observations)}
        self.assertEqual(len(enriched), 14)
        self.assertEqual(facts[seed.stable_name_key("Heavy // Hitter")][-1]["genreLabel"], "Deathcore")
        for name in selected:
            item = report["festivalNames"][seed.stable_name_key(name)]
            self.assertTrue(item["futureConcertResearchEnabled"])
            self.assertEqual(item["universeMembership"]["basis"], "validated_festival_archives")
            for flag in ("identityAuthenticated", "genreAuthenticated", "concertVerified", "publicationAllowed"):
                self.assertFalse(item[flag])
        for key, value in evidence.matched(original, day).items():
            self.assertTrue(all(item in facts[key] for item in value))
        projection = build(ENC, report, active(), today=day, revoked_events=set(), revoked_artists=set())
        self.assertEqual(projection["counts"]["admittedReferences"], len(admitted))
        self.assertEqual(projection["counts"]["concertResearchEligibleReferences"], len(admitted))
        self.assertFalse(projection["publicationAllowed"])
        self.assertEqual(projection["approvalsProposed"], 0)
        self.assertEqual(a["knownFestivals"][-1], snapshot)


if __name__ == "__main__":
    unittest.main()
