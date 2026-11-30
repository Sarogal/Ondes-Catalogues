"""Read-only live reproduction of named venue street conflicts.

Fresh official address and BAN/OSM evidence come first, even if the public
catalogue has no postcode. Only exact unresolved observations are looked up
in a bounded Acceslibre snapshot. No venue patch or approval is returned.
"""
from __future__ import annotations

import argparse
from collections import Counter
import datetime as dt
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "automation" / "concerts"))

import acceslibre_street_conflict as conflict
import existing_venue_geo_evidence as evidence
import ondes_acceslibre_advisory_cache as cache
from ondes_acceslibre_export import download, scan_file

MAX_VENUES = 4


def capture(catalogue, *, requested=(), limit=MAX_VENUES,
            source_for=evidence.registered_venue_source,
            verify=evidence.verify_venue_source):
    if (type(limit) is not int or not 1 <= limit <= MAX_VENUES
            or not isinstance(catalogue, dict)
            or not isinstance(catalogue.get("venues"), list)
            or len(requested) > limit or len(set(requested)) != len(requested)):
        raise ValueError("invalid bounded replay")
    venues = catalogue["venues"]
    if any(not isinstance(v, dict) or not isinstance(v.get("id"), str)
           for v in venues) or len({v["id"] for v in venues}) != len(venues):
        raise ValueError("invalid venue identities")
    queue = []
    for venue in venues:
        if evidence.eligible(venue):
            source = source_for(venue)
            if source is not None:
                queue.append((venue, source))
    # Requested public IDs are diagnostic inputs, not authority or an exception
    # to the normal validation. Prefer missing postcodes in the remaining slots.
    queue.sort(key=lambda pair: (
        pair[0]["id"] not in requested,
        cache._identity(pair[0].get("name"), pair[0].get("city"),
                        pair[0].get("postalCode")) is not None,
        pair[0]["id"]))
    selected = queue[:limit]
    outcomes = []
    observations = []
    for venue, source in selected:
        observed = []

        def observe(site, tags, position, center, website, match):
            if (cache._identity(site.get("name"), site.get("city"),
                                site.get("postalCode")) is not None
                    and evidence.geo.clean(site["name"]) == evidence.geo.clean(venue.get("name"))
                    and evidence.geo.clean(site["city"]) == evidence.geo.clean(venue.get("city"))):
                observed.append((dict(site), dict(tags), position, center, website, match))

        result = {"venueId": venue["id"]}
        try:
            verify(source, venue, street_conflict_observer=observe)
            result["status"] = "normal_verification_succeeded"
        except evidence.StandaloneGeoHeld as exc:
            result.update(status="held_geography", stage=exc.stage, detail=exc.detail)
            if (exc.stage == "registered_geo" and exc.detail == "osm_street_conflict"
                    and len(observed) == 1):
                observations.append((venue["id"], observed[0]))
        except evidence.StandaloneAddressHeld as exc:
            result.update(status="held_official_address", stage=exc.stage)
            if exc.fetch_failure is not None:
                result["fetch_failure"] = exc.fetch_failure
        except (ValueError, TypeError, KeyError, OSError, TimeoutError):
            result["status"] = "held_other"
        outcomes.append(result)
    return {
        "eligible_registered_venues": len(queue),
        "requested_not_eligible": sorted(set(requested) - {v["id"] for v, _ in queue}),
        "outcomes": outcomes,
    }, observations


def evaluate(report, observations, today, path=None):
    if type(today) is not dt.date:
        raise ValueError("invalid replay date")
    targets = {(site["name"], site["city"], site["postalCode"])
               for _, (site, _, _, _, _, _) in observations}
    if targets and path is None:
        raise ValueError("missing directory export")
    snapshot = (scan_file(path, lambda rows: cache.build(targets, rows, today))
                if targets else cache.build((), (), today))
    dossiers = {}
    counts = Counter()
    for vid, (site, tags, pos, center, website, match) in observations:
        row = cache.lookup(snapshot, site["name"], site["city"], site["postalCode"], today)
        if row is None:
            counts["no_unique_fresh_directory_hint"] += 1
            dossiers[vid] = "no_unique_fresh_directory_hint"
            continue
        result = conflict.corroborate(site, tags, pos, center, website, [row])
        label = ("corroborated_street_conflict" if result is not None
                 else "directory_corroboration_failed")
        counts[label] += 1
        dossiers[vid] = label
    return {
        "schema": "grossesondes.concert.acceslibre-live-replay.v1",
        "day": today.isoformat(),
        **report,
        "observed_street_conflicts": len(observations),
        "directory_rows_scanned": snapshot["rows_scanned"],
        "export_passes": int(bool(targets)),
        "corroboration_counts": dict(counts),
        "corroboration_by_venue": dossiers,
        "publicationAllowed": False,
        "publisherAuthorityGranted": False,
        "approvalsProposed": 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--concerts", type=Path, required=True)
    parser.add_argument("--day", type=dt.date.fromisoformat, required=True)
    parser.add_argument("--venue-id", action="append", default=[])
    parser.add_argument("--limit", type=int, default=MAX_VENUES)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--csv", type=Path)
    mode.add_argument("--live", action="store_true")
    args = parser.parse_args()
    catalogue = json.loads(args.concerts.read_text(encoding="utf-8"))
    report, observations = capture(catalogue, requested=args.venue_id, limit=args.limit)
    if args.live and observations:
        with TemporaryDirectory(prefix="concerts-street-replay-") as folder:
            export = Path(folder) / "erp.csv"
            download(export)
            result = evaluate(report, observations, args.day, export)
    else:
        result = evaluate(report, observations, args.day, args.csv)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
