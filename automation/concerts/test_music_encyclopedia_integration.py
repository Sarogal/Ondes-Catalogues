"""Integrated private encyclopedia, real production modules, no live network."""
import copy
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest

import artist_encyclopedia as artists
import festival_music_encyclopedia as festival
import wikidata_music_pages as wd
import wikidata_music_cycle as cycle

DAY = dt.date(2026, 11, 30)
NOW = dt.datetime(2026, 11, 30, 21, 0, tzinfo=dt.timezone.utc)
ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return json.loads((ROOT / path).read_text("utf-8"))


def row(qid, name, mbid=None):
    value = {"item": {"type": "uri", "value": wd.ENTITY + qid},
             "itemLabel": {"type": "literal", "value": name},
             "genreLabel": {"type": "literal", "value": "heavy metal music"}}
    if mbid:
        value["mbid"] = {"type": "literal", "value": mbid}
    return value


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalogue = read("docs/grossesondes/concerts.json")
        cls.festivals = read("docs/grossesondes/festivals.json")
        cls.manifest = read("automation/concerts/artist-tour-sources.json")
        cls.encyclopedia = artists.build(cls.catalogue, cls.manifest, DAY)
        cls.name = cls.catalogue["artists"][0]["name"]
        cls.aid = cls.catalogue["artists"][0]["id"]

    def run_step(self, now, prior=None, rows=None, offline=False, limit=1):
        def collect(*args, **kwargs):
            if offline:
                self.fail("Offline seed attempted a network request")
            return wd.make_page(*args, **kwargs,
                                request=lambda q: {"results": {"bindings": rows}})
        return cycle.step(self.encyclopedia, self.festivals, now, prior=prior,
                          build=festival.build, collect=collect,
                          held_error=wd.ServiceHeld, page_error=wd.PageError,
                          limit=limit, allow_network=not offline)

    def test_real_catalogues_and_offline_activation_gate(self):
        state = self.run_step(NOW, offline=True)
        self.assertEqual(state["lastOutcome"], "offline_seed_refreshed")
        self.assertEqual(state["pages"], {})
        self.assertEqual(state["successfulPages"], 0)
        self.assertIsNone(state["lastAttempt"])
        self.assertEqual(len(self.encyclopedia["artists"]), len(self.catalogue["artists"]))
        self.assertGreater(state["research"]["counts"]["currentFestivalNames"], 0)
        self.assertEqual(state["research"]["wikidataCandidates"], {})
        self.assertFalse(state["publicationAllowed"])

    def test_actual_chain_deduplicates_and_preserves_checkpoint_after_restart(self):
        before = copy.deepcopy((self.catalogue, self.festivals, self.encyclopedia))
        seed = self.run_step(NOW, offline=True)
        one = self.run_step(NOW, prior=seed, rows=[row("Q1", self.name)])
        self.assertEqual(one["successfulPages"], 1)
        self.assertEqual(one["pages"]["Q38848"]["nextCursor"], "Q1")
        candidate = one["research"]["wikidataCandidates"]["Q1"]
        self.assertIn(self.aid, candidate["possibleConcertArtistIds"])
        self.assertFalse(candidate["identityAuthenticated"])
        self.assertFalse(candidate["genreAuthenticated"])
        self.assertFalse(candidate["concertVerified"])
        self.assertFalse(candidate["officialWebsiteAuthenticated"])
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "music.json"
            cycle.write_state(target, one)
            old = cycle.read_json(target)
            refresh = self.run_step(NOW + dt.timedelta(minutes=1), prior=old, offline=True)
            self.assertEqual(refresh["pages"], old["pages"])
            self.assertEqual(refresh["notBefore"], old["notBefore"])
            two = self.run_step(NOW + dt.timedelta(hours=1), prior=refresh,
                                rows=[row("Q1", self.name,
                                          "9e46b72e-49d5-4c54-9001-68c15dfebc2e")])
            self.assertEqual(two["successfulPages"], 2)
            self.assertEqual(len(two["research"]["wikidataCandidates"]), 1)
            self.assertEqual(two["research"]["wikidataCandidates"]["Q1"]["musicbrainzIdHints"],
                             ["9e46b72e-49d5-4c54-9001-68c15dfebc2e"])
            cycle.write_state(target, two)
            self.assertEqual(cycle.read_json(target), two)
        self.assertEqual((self.catalogue, self.festivals, self.encyclopedia), before)

    def test_real_collector_failure_preserves_previous_data(self):
        first = self.run_step(NOW, rows=[row("Q1", self.name)])
        bad = self.run_step(NOW + dt.timedelta(hours=1), prior=first,
                            rows=[row("Q0", self.name)])
        self.assertEqual(bad["lastOutcome"], "invalid_page_held")
        self.assertEqual(bad["pages"], first["pages"])
        self.assertEqual(bad["successfulPages"], first["successfulPages"])
        self.assertEqual(bad["research"]["wikidataCandidates"],
                         first["research"]["wikidataCandidates"])
        self.assertEqual(bad["approvalsProposed"], 0)


    def test_workflow_private_boundary_and_network_disabled_by_default(self):
        workflow = (ROOT / ".github/workflows/grossesondes-concerts-private-intake-on-public-runners.yml").read_text("utf-8")
        self.assertIn("github.ref == 'refs/heads/main'", workflow)
        self.assertNotIn("\n  pull_request:", workflow)
        self.assertNotIn("\n  pull_request_target:", workflow)
        self.assertIn("group: grossesondes-concerts-public-private-intake", workflow)
        self.assertIn("cancel-in-progress: false", workflow)
        start = workflow.index("- name: Actualiser le référentiel commun Concerts et Festivals (privé)")
        end = workflow.index("- name: Croiser les annonces officielles", start)
        step = workflow[start:end]
        self.assertIn("steps.music_encyclopedia.outputs.ready == 'true'", step)
        self.assertIn("network_args=(--offline)", step)
        self.assertIn("\"$MUSIC_WIKIDATA_ENABLED\" = 'enabled'", step)
        self.assertIn("timeout 75s", step)
        self.assertIn("--state confidential/automation/concerts/intake/music-encyclopedia-research.json", step)
        self.assertIn("> \"$RUNNER_TEMP/concerts-private-logs/music-encyclopedia-cycle.log\" 2>&1", step)
        self.assertNotIn("secrets.", step)
        self.assertNotIn("upload-artifact", step)
        refresh = "- name: Reprojeter les admissions musicales après actualisation"
        index = "- name: Indexer les mémoires musicales existantes"
        refresh_start = workflow.index(refresh, start)
        index_start = workflow.index(index, refresh_start)
        refresh_step = workflow[refresh_start:index_start]
        self.assertIn("steps.music_common_research.outputs.ready == 'true'", refresh_step)
        self.assertIn("music_encyclopedia_active_profiles.py", refresh_step)
        self.assertIn("--music-research confidential/automation/concerts/intake/music-encyclopedia-research.json", refresh_step)
        self.assertNotIn("wikidata_music_cycle.py", refresh_step)
        self.assertNotIn("secrets.", refresh_step)
        self.assertNotIn("upload-artifact", refresh_step)
        archive = workflow[workflow.index("- name: Conserver uniquement le registre et les revues dans le dépôt privé"):]
        self.assertIn("working-directory: confidential", archive)
        self.assertIn("git add --sparse -- automation/concerts/intake/music-encyclopedia-research.json", archive)
        self.assertNotIn("git push --force", archive)


if __name__ == "__main__":
    unittest.main()
