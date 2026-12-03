"""Workflow cutover guards: default legacy behaviour must not change."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
LEGACY = ROOT / ".github/workflows/grossesondes-concerts-private-intake-on-public-runners.yml"
RECIPROCAL = ROOT / ".github/workflows/music-international-publisher-pilot.yml"
MODE = "vars.GROSSES_ONDES_MUSIC_COMMON_MODE"


class MusicManualCutoverTests(unittest.TestCase):
    def test_legacy_name_research_paused_only_in_manual_pilot(self):
        text = LEGACY.read_text(encoding="utf-8")
        step = text.split("      - name: Rechercher les sites d'artistes dans Wikidata",1)[1]
        step = step.split("\n      - name:",1)[0]
        self.assertIn("if: steps.access.outputs.ready == 'true' && "+MODE+" != 'manual-pilot'",step)
        self.assertIn("open_world_wikidata.py",step)

    def test_legacy_discovery_retains_offline_seeding(self):
        text = LEGACY.read_text(encoding="utf-8")
        step = text.split("id: music_common_research",1)[1].split("\n      - name:",1)[0]
        self.assertIn("network_args=(--offline)",step)
        self.assertIn('if [[ "$MUSIC_WIKIDATA_ENABLED" = \'enabled\' && "$MUSIC_COMMON_MODE" != \'manual-pilot\' ]]; then',step)
        self.assertIn("wikidata_music_cycle.py",step)
        self.assertIn('"${network_args[@]}"',step)

    def test_legacy_reciprocal_pauses_manual_and_scheduled(self):
        text = RECIPROCAL.read_text(encoding="utf-8")
        self.assertIn(MODE+" != 'manual-pilot' && (github.event_name",text)
        self.assertIn("vars.GROSSES_ONDES_MUSIC_INTERNATIONAL_AUTO_ENABLED == 'enabled'",text)
