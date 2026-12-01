"""No-network tests for the directory-memory reuse index."""
import datetime as dt
import unittest

import festival_music_encyclopedia as seed
import music_existing_directory_index as index

DAY = dt.date(2026, 11, 30)
MB = "9e46b72e-49d5-4c54-9001-68c15dfebc2e"
ENC = {"schema": seed.ENCYCLOPEDIA, "publicationAllowed": False, "approvalsProposed": 0,
       "artists": {"a1": {"artistId": "a1", "name": "Arc", "aliases": ["The Arc"],
                           "status": "catalogue_identity"}}}
FEST = seed.build(ENC, {"schema": 1, "festivals": [{"slug": "one", "lineup": ["Other"]}]}, DAY)


def memory(source, entries):
    return {"schema": index.SOURCES[source][0], "publicationAllowed": False,
            "approvalsProposed": 0, "entries": entries}


def obs(label, field, ident, **extra):
    return {"artistName": label, "checkedAt": DAY.isoformat(), "identityVerified": False,
            "publicationAllowed": False, "status": "hypothesis", field: ident, **extra}


class ExistingMemoryTests(unittest.TestCase):
    def test_overlap_is_not_identity_and_supplemental_genre_not_copied(self):
        wd = memory("wikidata", {"arc": obs("Arc", "qid", "Q123")})
        mb = memory("musicbrainz", {"arc": obs("ARC", "mbid", MB, genres=["heavy metal"],
                    homepageHints=["https://arc.example.org/"])})
        report = index.build(ENC, FEST, wd, mb, DAY)
        row = report["nameBuckets"]["arc"]
        self.assertEqual(len(row["observations"]), 2)
        self.assertEqual(row["possibleConcertArtistIds"], ["a1"])
        self.assertTrue(row["directoryNameOverlap"])
        self.assertFalse(row["identityAuthenticated"])
        self.assertFalse(row["genreAuthenticated"])
        self.assertFalse(row["publicationAllowed"])
        self.assertNotIn("heavy metal", str(report))
        self.assertNotIn("https://arc.example.org/", str(report))
        self.assertEqual(report["approvalsProposed"], 0)

    def test_distinct_names_same_external_id_remain_separate(self):
        wd = memory("wikidata", {"arc": obs("Arc", "qid", "Q123"),
                                  "other": obs("Other", "qid", "Q123"),
                                  "new": obs("New", "qid", "Q456")})
        report = index.build(ENC, FEST, wd, memory("musicbrainz", {}), DAY)
        self.assertEqual(report["counts"]["normalizedNames"], 3)
        self.assertEqual(report["counts"]["namesOutsideCurrentCatalogues"], 1)
        self.assertEqual(report["counts"]["identifierConflictOrAliasNames"], 2)
        self.assertEqual(report["nameBuckets"]["other"]["possibleFestivalNameIds"],
                         [seed.stable_name_key("Other")])

    def test_invalid_or_nonhypothesis_rows_ignored(self):
        wd = memory("wikidata", {"arc": dict(obs("Arc", "qid", "Q123"), identityVerified=True),
                                 "wrong": obs("Other", "qid", "Q456"),
                                 "new": obs("New", "qid", "Q0"),
                                 "future": dict(obs("Future", "qid", "Q456"), checkedAt="2027-01-01"),
                                 "held": dict(obs("Held", "qid", "Q456"), status="identity_held")})
        self.assertEqual(index.build(ENC, FEST, wd, memory("musicbrainz", {}), DAY)["nameBuckets"], {})

    def test_invalid_memory_contract_fails_closed(self):
        wd = memory("wikidata", {})
        wd["publicationAllowed"] = True
        with self.assertRaises(ValueError):
            index.build(ENC, FEST, wd, memory("musicbrainz", {}), DAY)


    def test_cli_writes_derived_index_and_preserves_previous_on_failure(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import wikidata_music_cycle as cycle

        state = cycle.new_state()
        state["research"] = FEST
        wd = memory("wikidata", {"arc": obs("Arc", "qid", "Q123")})
        mb = memory("musicbrainz", {"arc": obs("Arc", "mbid", MB)})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = {"encyclopedia": ENC, "state": state, "wikidata": wd,
                    "musicbrainz": mb}
            args = ["index"]
            for name, value in data.items():
                target = root / (name + ".json")
                target.write_text(json.dumps(value), encoding="utf-8")
                args += ["--" + name, str(target)]
            output = root / "index.json"
            args += ["--out", str(output)]
            with patch("sys.argv", args):
                self.assertEqual(index.main(), 0)
            original = output.read_bytes()
            report = json.loads(original)
            self.assertEqual(report["counts"]["namesInBothDirectories"], 1)
            self.assertFalse(report["publicationAllowed"])
            wd["publicationAllowed"] = True
            (root / "wikidata.json").write_text(json.dumps(wd), encoding="utf-8")
            with patch("sys.argv", args):
                self.assertEqual(index.main(), 1)
            self.assertEqual(output.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
