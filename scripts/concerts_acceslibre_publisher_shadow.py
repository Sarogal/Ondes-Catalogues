"""Shadow Publisher rehearsal for corroborated street conflicts.

Two separately acquired official/BAN/OSM/Acceslibre passes must agree.
The existing Publisher contract is exercised in memory with an explicit
experimental verifier. Its production verifier and approval ledger are
unchanged. No correction, signature or private proof is persisted.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import concerts_acceslibre_live_replay as live
import concert_existing_venue_geo_contract as contract


def collect_pass(catalogue, today, requested, *, acquire=live.capture,
                 source_for=live.evidence.registered_venue_source,
                 download=live.download):
    report, observations = acquire(catalogue, requested=requested, limit=len(requested))
    if not observations:
        return {}, report
    targets = {(site["name"], site["city"], site["postalCode"])
               for _, (site, _, _, _, _, _) in observations}
    with TemporaryDirectory(prefix="concerts-shadow-replay-") as folder:
        export = Path(folder) / "erp.csv"
        download(export)
        snapshot = live.scan_file(export, lambda rows: live.cache.build(targets, rows, today))
    venues = {v["id"]: v for v in catalogue["venues"]}
    candidates = {}
    for vid, (site, tags, position, center, website, match) in observations:
        row = live.cache.lookup(snapshot, site["name"], site["city"], site["postalCode"], today)
        proof = live.conflict.corroborate(site, tags, position, center, website, [row])
        source = source_for(venues[vid])
        if proof is None or source is None or len(match) != 4 or tuple(match[1:3]) != tuple(position):
            continue
        proposal = {"schema": contract.evidence.SCHEMA, "venueId": vid,
                    "eventId": None, "eventDate": None,
                    "officialUrl": source, "officialVenueSourceUrl": source,
                    "originalVenue": dict(venues[vid]),
                    "venuePatch": {"address": site["address"], "postalCode": site["postalCode"],
                                   "latitude": match[1], "longitude": match[2],
                                   "geoSource": match[0], "geoPrecision": match[3]},
                    "publicationAllowed": False, "publisherAuthorityGranted": False}
        # Only an in-memory simulation of the current structural contract.
        # The default production verifier still rejects this conflict.
        contract.plan(contract.signed_proposal(proposal, today), catalogue, today)
        candidates[vid] = (proposal, proof["acceslibreId"], proof["osmStreet"])
    return candidates, report


def rehearse(catalogue, today, requested, *, collect=collect_pass):
    if (type(today) is not dt.date or not 1 <= len(requested) <= 4
            or len(set(requested)) != len(requested)):
        raise ValueError("invalid bounded shadow replay")
    first, first_report = collect(catalogue, today, requested)
    second, second_report = collect(catalogue, today, requested)
    stable = {vid: item for vid, item in first.items() if second.get(vid) == item}
    rows = [contract.signed_proposal(item[0], today) for item in stable.values()]

    def fresh(source, original):
        item = second.get(original["id"])
        if item is None or item[0]["officialUrl"] != source or item[0]["originalVenue"] != original:
            raise ValueError("independent shadow replay differs")
        return item[0]

    if rows:
        normalized, plans = contract.prepare(
            catalogue, {contract.KEY: rows}, today, verify_standalone=fresh)
        # Verify the contract's in-memory delta, never serialize a corrected catalogue.
        applied = contract.apply(normalized, plans)
        if applied != len(rows):
            raise ValueError("shadow application count differs")
    else:
        applied = 0
    return {"schema": "grossesondes.concert.acceslibre-publisher-shadow.v1",
            "day": today.isoformat(), "first_candidates": len(first),
            "second_candidates": len(second), "stable_candidates": len(stable),
            "shadow_contract_passes": applied,
            "stable_venue_ids": sorted(stable),
            "changed_or_missing_venue_ids": sorted((set(first) | set(second)) - set(stable)),
            "first_outcomes": first_report["outcomes"],
            "second_outcomes": second_report["outcomes"],
            "publicationAllowed": False, "publisherAuthorityGranted": False,
            "approvalsPersisted": 0, "publicWrites": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--concerts", type=Path, required=True)
    parser.add_argument("--day", type=dt.date.fromisoformat, required=True)
    parser.add_argument("--venue-id", action="append", required=True)
    args = parser.parse_args()
    catalogue = json.loads(args.concerts.read_text(encoding="utf-8"))
    print(json.dumps(rehearse(catalogue, args.day, args.venue_id), ensure_ascii=False))


if __name__ == "__main__":
    main()
