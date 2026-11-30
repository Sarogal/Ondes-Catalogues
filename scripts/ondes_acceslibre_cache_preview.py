"""Experimental shared cache producer; one national export, no publication.

P'tites Ondes keeps its existing name/municipality/department selection.
Concerts retains exact name/city/postcode. The shared cache stores only
directory hints; no address, source or event authority is transferred.
"""
from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import ondes_acceslibre_advisory_cache as cache
from ondes_acceslibre_export import download, scan_file
from ptitesondes_acceslibre_geo_hints import scan as scan_children, _name
from ptitesondes_catalogue_geo_research import research_queue
from proof import norm


def produce(concerts, children, today, path):
    if (concerts.get("schemaVersion") != 1
            or not isinstance(concerts.get("venues"), list)):
        raise ValueError("invalid_concert_catalogue")
    go_counts = {}
    for venue in concerts["venues"]:
        if not isinstance(venue, dict):
            raise ValueError("invalid_concert_venue")
        key = cache._identity(venue.get("name"), venue.get("city"),
                              venue.get("postalCode"))
        if key is not None:
            go_counts[key] = go_counts.get(key, 0) + 1
    go = {key for key, count in go_counts.items() if count == 1}
    po = {(norm(group["city"]), _name(group["venue"]))
          for group in research_queue(children, today)["research_groups"]}
    if len(go) + len(po) > cache.MAX_TARGETS:
        raise ValueError("shared target cap exceeded")

    def consume(rows):
        buckets = {}
        total = 0

        def observed():
            nonlocal total
            for row in rows:
                total += 1
                key = cache._identity(row.get("name"), row.get("commune"),
                                      row.get("postal_code"))
                if key is not None and (key in go or
                        (key[1], _name(row["name"])) in po):
                    if key not in buckets:
                        if len(buckets) >= cache.MAX_TARGETS:
                            raise ValueError("shared capture cap exceeded")
                        buckets[key] = []
                    bucket = buckets[key]
                    # Two distinct projected rows are sufficient to record
                    # ambiguity. Keep malformed competitors, never drop them.
                    projected = cache._project(row)
                    if projected is None:
                        projected = {"name": key[0], "commune": key[1],
                                     "postal_code": key[2], "id": ""}
                    if len(bucket) < 2 and projected not in bucket:
                        bucket.append(projected)
                yield row

        children_report = scan_children(children, today, observed())
        if children_report["rows_scanned"] != total:
            raise ValueError("incomplete national scan")
        po_accepted = set()
        for item in children_report["hints"].values():
            hint = item["hint"]
            key = cache._identity(hint["name"], hint["city"], hint["postcode"])
            if key is not None:
                po_accepted.add(key)
        targets = go | po_accepted
        snapshot = cache.build(sorted(targets),
            (row for key in sorted(targets) for row in buckets.get(key, ())), today)
        # Cache build only reads the bounded selected rows; keep national scan
        # and compact replay counts separate.
        snapshot["national_rows_scanned"] = total
        summary = {
            "schema": "ondes.acceslibre.shared-cache-preview.v1",
            "national_rows_scanned": total, "export_passes": 1,
            "concert_targets": len(go),
            "concert_ambiguous_catalogue_identities": sum(
                count for count in go_counts.values() if count > 1), "children_accepted_targets": len(po_accepted),
            "shared_targets": len(go & po_accepted),
            "concert_cache_hits": sum(cache.lookup(snapshot, *key, today) is not None for key in go),
            "children_cache_hits": sum(cache.lookup(snapshot, *key, today) is not None for key in po_accepted),
            "cached_entries": len(snapshot["entries"]),
            "cache_bytes": len(json.dumps(snapshot, ensure_ascii=False).encode("utf-8")),
            "publication_ready": False, "public_writes": 0,
        }
        if summary["cache_bytes"] > cache.MAX_BYTES:
            raise ValueError("shared cache exceeds byte cap")
        return snapshot, summary
    return scan_file(path, consume)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--concerts", type=Path, required=True)
    parser.add_argument("--children", type=Path, required=True)
    parser.add_argument("--day", type=date.fromisoformat, required=True)
    parser.add_argument("--local-cache", type=Path)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--csv", type=Path)
    modes.add_argument("--live", action="store_true")
    args = parser.parse_args()
    concerts = json.loads(args.concerts.read_text(encoding="utf-8"))
    children = json.loads(args.children.read_text(encoding="utf-8"))
    if args.live:
        with TemporaryDirectory(prefix="ondes-cache-preview-") as folder:
            export = Path(folder) / "erp.csv"
            download(export)
            snapshot, summary = produce(concerts, children, args.day, export)
    else:
        snapshot, summary = produce(concerts, children, args.day, args.csv)
    if args.local_cache is not None:
        # Exclusive create: do not overwrite existing production state.
        with args.local_cache.open("x", encoding="utf-8") as stream:
            json.dump(snapshot, stream, ensure_ascii=False)
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
