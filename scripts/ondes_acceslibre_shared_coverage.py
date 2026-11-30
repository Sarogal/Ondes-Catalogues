"""Measure two catalogue coverages using ONE Acceslibre CSV stream.

Read-only experiment; no new publication authority or cross-repository writes.
Concerts counts are navigation hints only, not a geographical proof.
"""
from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from proof import norm
from ondes_acceslibre_export import download, scan_file
from ptitesondes_acceslibre_geo_hints import scan as scan_children


class ConcertCoverage:
    """Bounded per-target identity buckets; no full export in memory."""
    def __init__(self, catalogue):
        if catalogue.get("schemaVersion") != 1 or not isinstance(catalogue.get("venues"), list):
            raise ValueError("invalid_concert_catalogue")
        self.targets = {}
        self.buckets = {}
        for venue in catalogue["venues"]:
            if not isinstance(venue, dict):
                raise ValueError("invalid_concert_venue")
            name, city = norm(venue.get("name")), norm(venue.get("city"))
            postcode = venue.get("postalCode")
            if not name or not city or not isinstance(postcode, str) or not re.fullmatch(r"[0-9]{5}", postcode):
                continue
            key = (name, city, postcode)
            self.targets[key] = self.targets.get(key, 0) + 1
        self.rows = 0

    def observe(self, row):
        self.rows += 1
        key = (norm(row.get("name")), norm(row.get("commune")), row.get("postal_code"))
        if key not in self.targets:
            return
        bucket = self.buckets.setdefault(key, {})
        if len(bucket) >= 2:
            return
        rid = row.get("id")
        fields = tuple(row.get(k) for k in (
            "numero", "voie", "code_insee", "latitude", "longitude", "site_internet"))
        if not isinstance(rid, str) or not rid.strip() or len(rid) > 100:
            bucket[None] = None
        elif rid in bucket and bucket[rid] != fields:
            bucket[None] = None
        else:
            bucket[rid] = fields

    def report(self):
        unique = ambiguous = missing = 0
        for key, count in self.targets.items():
            bucket = self.buckets.get(key, {})
            if len(bucket) > 1 or (bucket and count > 1):
                ambiguous += count
            elif len(bucket) == 1 and None not in bucket:
                unique += count
            else:
                missing += count
        return dict(eligible_venues=sum(self.targets.values()),
                    rows_scanned=self.rows, unique_identity_hints=unique,
                    ambiguous_venues=ambiguous, unmatched_venues=missing,
                    publication_ready=False, public_writes=0)


def scan_both(concerts, children, today, path):
    coverage = ConcertCoverage(concerts)

    def consume(rows):
        def observed():
            for row in rows:
                coverage.observe(row)
                yield row
        child_report = scan_children(children, today, observed())
        concert_report = coverage.report()
        if child_report["rows_scanned"] != concert_report["rows_scanned"]:
            raise ValueError("incomplete_shared_export_scan")
        return {"schema": "ondes.acceslibre.shared-coverage.v1",
                "day": today.isoformat(), "export_passes": 1,
                "concerts": concert_report,
                "children": {k: v for k, v in child_report.items() if k != "hints"},
                "publication_ready": False, "public_writes": 0}
    return scan_file(path, consume)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--concerts", type=Path, required=True)
    parser.add_argument("--children", type=Path, required=True)
    parser.add_argument("--day", type=date.fromisoformat, required=True)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--csv", type=Path)
    modes.add_argument("--live", action="store_true")
    args = parser.parse_args()
    concerts = json.loads(args.concerts.read_text(encoding="utf-8"))
    children = json.loads(args.children.read_text(encoding="utf-8"))
    if args.live:
        with TemporaryDirectory(prefix="ondes-acceslibre-") as folder:
            path = Path(folder) / "erp.csv"
            download(path)
            report = scan_both(concerts, children, args.day, path)
    else:
        report = scan_both(concerts, children, args.day, args.csv)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
