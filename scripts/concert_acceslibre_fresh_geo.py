"""Fresh, independent verification of a registered venue's street conflict.

No advisory cache from another process is accepted. A complete bounded
national export is acquired after the fresh official/BAN/OSM observation.
This verifier returns a research proposal only; the Publisher must compare
its exact contents to the append-only attestation before applying a patch.
"""
from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

# Support both the Publisher CLI and the intake module's package import.
SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
from scripts import concerts_acceslibre_live_replay as live

MAX_NEW_PROOFS_PER_PREPARE = 1


def verify(source, venue, today):
    if (type(today) is not dt.date or not isinstance(venue, dict)
            or not isinstance(venue.get("id"), str)
            or not isinstance(source, str)
            or live.evidence.registered_venue_source(venue) != source
            or not live.evidence.eligible(venue)):
        raise ValueError("unregistered or ineligible Acceslibre venue")
    vid = venue["id"]
    _, observations = live.capture({"venues": [venue]}, requested=[vid], limit=1)
    if len(observations) != 1 or observations[0][0] != vid:
        raise ValueError("fresh unique street conflict not observed")
    site, tags, position, center, website, match = observations[0][1]
    if (not isinstance(match, tuple) or len(match) != 4
            or tuple(match[1:3]) != tuple(position)):
        raise ValueError("fresh OSM feature identity missing")
    targets = [(site["name"], site["city"], site["postalCode"])]
    with TemporaryDirectory(prefix="concerts-publisher-acceslibre-") as folder:
        export = Path(folder) / "erp.csv"
        live.download(export)
        try:
            snapshot = live.scan_file(export, lambda rows: live.cache.build(targets, rows, today))
        except (csv.Error, IndexError) as exc:
            # A malformed or truncated directory export is unavailable
            # evidence, not a fatal error for unrelated Publisher work.
            raise ValueError("invalid national Acceslibre export") from exc
    row = live.cache.lookup(snapshot, *targets[0], today)
    proof = live.conflict.corroborate(site, tags, position, center, website, [row])
    if proof is None:
        raise ValueError("fresh Acceslibre corroboration absent")
    return {"schema": live.evidence.SCHEMA, "venueId": vid,
            "eventId": None, "eventDate": None,
            "officialUrl": source, "officialVenueSourceUrl": source,
            "originalVenue": dict(venue),
            "venuePatch": {"address": site["address"], "postalCode": site["postalCode"],
                           "latitude": match[1], "longitude": match[2],
                           "geoSource": match[0], "geoPrecision": match[3]},
            "acceslibreEvidence": {"id": proof["acceslibreId"],
                                  "osmStreet": proof["osmStreet"]},
            "publicationAllowed": False, "publisherAuthorityGranted": False}
