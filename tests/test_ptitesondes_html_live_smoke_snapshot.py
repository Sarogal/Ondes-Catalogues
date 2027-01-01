"""Bounded local catalogue reads for the institutional HTML smoke."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ptitesondes_html_index_detail_live_smoke import (
    MAX_SNAPSHOT_BYTES, _read_catalogue_snapshot,
)
from ptitesondes_public_catalogue_live_drift import MAX_BYTES


class SmokeSnapshotTests(unittest.TestCase):
    def test_limit_matches_public_catalogue_drift(self):
        self.assertEqual(MAX_SNAPSHOT_BYTES, MAX_BYTES)

    def test_growing_catalogue_above_old_cap_is_readable(self):
        expected = {"updated_at": "2026-12-30", "events": []}
        payload = json.dumps(expected).encode() + b" " * 2_002_264
        with TemporaryDirectory() as root:
            path = Path(root) / "sorties.json"
            path.write_bytes(payload)
            self.assertEqual(_read_catalogue_snapshot(path), expected)

    def test_oversize_catalogue_fails_closed(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "sorties.json"
            with path.open("wb") as stream:
                stream.truncate(MAX_SNAPSHOT_BYTES + 1)
            with self.assertRaisesRegex(ValueError, "historical_snapshot_oversize"):
                _read_catalogue_snapshot(path)

    def test_invalid_json_still_fails_closed(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "sorties.json"
            path.write_bytes(b"not-json")
            with self.assertRaises(ValueError):
                _read_catalogue_snapshot(path)


if __name__ == "__main__":
    unittest.main()
