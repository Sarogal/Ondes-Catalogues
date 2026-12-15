"""Derived private visual library from existing qualified source memories.

Rebuild on each encyclopedia cycle. Neither an old name match nor a stored
qualification report grants admission. No network, asset download or rights
clearance. The original source documents keep historical observations.
"""
from pathlib import Path
import sys
import datetime as dt
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import music_visual_reference_inventory as inventory
import artist_genre_preflight as preflight
from scripts import music_international_admission_scheduler as scheduler
from scripts import musicbrainz_batch_pilot_storage as batch_store
from scripts import music_logo_backfill as backfill

SCHEMA = "grossesondes.music.active-visual-library.v1"


def build(encyclopedia, official, batch, admissions, *, today, names=None):
    scheduler.validate(admissions)
    international = admissions["admissions"]
    eligible = inventory.eligible_artist_refs(encyclopedia, international, today=today)
    rows = []
    if official is not None:
        if (not isinstance(official, dict) or official.get("schema") != preflight.SCHEMA
                or official.get("publicationAllowed") is not False
                or official.get("approvalsProposed") != 0
                or dt.date.fromisoformat(official["asOf"]) > today):
            raise ValueError("Invalid official visual source memory")
        state = official.get("visualReferences", inventory.empty())
        for row in inventory.validate(state):
            aid = row["artistReference"]
            if (row["artistSource"] == "concert" and ("concert", aid) in eligible
                    and row["sourceKind"] == "artist_official"
                    and row["sourcePage"] in encyclopedia["artists"][aid]["officialSourceUrls"]
                    and dt.date.fromisoformat(row["observedAt"]) <= today):
                rows.append(row)
    if batch is not None:
        batch_store.validate(batch)
        for day, report in sorted(batch["reports"].items()):
            if dt.date.fromisoformat(day) > today:
                raise ValueError("Future visual source report")
            for hint in report.get("logoFileHints", []):
                q = hint["wikidataId"]
                if ("international", q) not in eligible:
                    continue
                artist = international["artists"][q]
                if (artist["musicbrainzId"] != hint["musicbrainzId"]
                        or dt.date.fromisoformat(artist["admittedAt"]) > today):
                    continue
                for filename in hint["commonsFilenames"]:
                    rows.append({"artistSource": "international", "artistReference": q,
                        "sourceKind": "wikimedia_commons",
                        "sourcePage": "https://www.wikidata.org/wiki/" + q,
                        "imageUrl": "https://commons.wikimedia.org/wiki/Special:FilePath/" +
                                    quote(filename.replace(" ", "_"), safe=""),
                        "observedAt": day, "variant": "unknown", "sha256": None,
                        "rightsStatus": "unknown", "rightsEvidenceUrl": None})
    if names is not None:
        if (names.get("schema") != "grossesondes.concert.wikidata-research.v1"
                or names.get("publicationAllowed") is not False or names.get("approvalsProposed") != 0):
            raise ValueError("Invalid visual backfill source")
        for q, hint in backfill.read(names, today=today)["groups"].items():
            if (("international", q) not in eligible or hint["status"] != "found"
                    or international["artists"][q]["musicbrainzId"] != hint["musicbrainzId"]):
                continue
            for filename in hint["commonsFilenames"]:
                rows.append({"artistSource": "international", "artistReference": q,
                    "sourceKind": "wikimedia_commons",
                    "sourcePage": "https://www.wikidata.org/wiki/" + q,
                    "imageUrl": "https://commons.wikimedia.org/wiki/Special:FilePath/" +
                                quote(filename.replace(" ", "_"), safe=""),
                    "observedAt": hint["observedOn"], "variant": "unknown", "sha256": None,
                    "rightsStatus": "unknown", "rightsEvidenceUrl": None})
    active = inventory.add(inventory.empty(), rows, encyclopedia=encyclopedia,
                           international=international, today=today)
    counts = inventory.coverage(active)
    counts.update(eligibleArtistReferences=len(eligible),
                  officialObservations=sum(row["artistSource"] == "concert"
                                           for row in active["references"]),
                  internationalObservations=sum(row["artistSource"] == "international"
                                                for row in active["references"]))
    return {"schema": SCHEMA, "asOf": today.isoformat(),
            "officialMemoryAvailable": official is not None,
            "batchMemoryAvailable": batch is not None,
            "inventory": active, "counts": counts,
            "recognitionAllowed": False, "publicationAllowed": False,
            "eventPublicationAllowed": False}
