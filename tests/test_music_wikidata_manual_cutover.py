"""Workflow cutover guards: default legacy behaviour must not change."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
LEGACY = ROOT / ".github/workflows/grossesondes-concerts-private-intake-on-public-runners.yml"
RECIPROCAL = ROOT / ".github/workflows/music-international-publisher-pilot.yml"
MODE = "vars.GROSSES_ONDES_MUSIC_COMMON_MODE"


class MusicManualCutoverTests(unittest.TestCase):
    def test_legacy_name_research_paused_in_protected_modes(self):
        text = LEGACY.read_text(encoding="utf-8")
        step = text.split("      - name: Rechercher les sites d'artistes dans Wikidata",1)[1]
        step = step.split("\n      - name:",1)[0]
        self.assertIn("if: steps.access.outputs.ready == 'true' && "+MODE+" != 'manual-pilot' && "+MODE+" != 'autonomous'",step)
        self.assertIn("open_world_wikidata.py",step)

    def test_legacy_discovery_retains_offline_seeding(self):
        text = LEGACY.read_text(encoding="utf-8")
        step = text.split("id: music_common_research",1)[1].split("\n      - name:",1)[0]
        self.assertIn("network_args=(--offline)",step)
        self.assertIn('if [[ "$MUSIC_WIKIDATA_ENABLED" = \'enabled\' && "$MUSIC_COMMON_MODE" != \'manual-pilot\' && "$MUSIC_COMMON_MODE" != \'autonomous\' ]]; then',step)
        self.assertIn("wikidata_music_cycle.py",step)
        self.assertIn('"${network_args[@]}"',step)

    def test_legacy_reciprocal_pauses_manual_and_scheduled(self):
        text = RECIPROCAL.read_text(encoding="utf-8")
        self.assertIn(MODE+" != 'manual-pilot' && "+MODE+" != 'autonomous' && (github.event_name",text)
        self.assertIn("vars.GROSSES_ONDES_MUSIC_INTERNATIONAL_AUTO_ENABLED == 'enabled'",text)

    def test_autonomous_mode_excludes_legacy_archive_writers(self):
        text = (ROOT / ".github/workflows/musicbrainz-artist-dump-pilot.yml").read_text(encoding="utf-8")
        step = text.split("  pilot:",1)[1].split("    runs-on:",1)[0]
        self.assertIn(MODE+" != 'autonomous' || !contains(fromJSON(",step)
        for mode in ("storage-bootstrap","storage-refresh","genre-storage-bootstrap","genre-storage-refresh"):
            self.assertIn('"'+mode+'"',step)
        self.assertNotIn('"storage-preview"',step)
        self.assertNotIn('"genre-storage-preview"',step)

    def test_autonomous_mode_allows_only_memory_bootstrap_preview(self):
        text = (ROOT / ".github/workflows/music-pilot-memory-bootstrap.yml").read_text(encoding="utf-8")
        job = text.split("  memory:",1)[1].split("    runs-on:",1)[0]
        self.assertIn("("+MODE+" != 'autonomous' || inputs.mode == 'preview')",job)

    def test_historical_first_batch_stays_manual_only(self):
        text = (ROOT / ".github/workflows/music-wikidata-first-batch.yml").read_text(encoding="utf-8")
        job = text.split("  qualify:",1)[1].split("    concurrency:",1)[0]
        self.assertIn(MODE+" == 'manual-pilot'",job)
        self.assertNotIn("autonomous",job)
