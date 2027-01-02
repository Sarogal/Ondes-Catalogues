"""Private handoff preview from DATAtourisme memory to existing Lieux research.

No network, qualification, publication, or actual queue write. The existing
research schema accepts city/venue leads, but its farm-specific evidence and
public category are not enabled here. Preserve source attribution separately.
"""
from collections import Counter, defaultdict
from hashlib import sha256
import json
import re
import unicodedata

from ptitesondes_datatourisme_family_place_discovery import FLAGS
from ptitesondes_datatourisme_family_place_memory import validate_state
from ptitesondes_places import validate as validate_public_places

SCHEMA = "ptitesondes.datatourisme_place_research_handoff_preview.v1"
MAX_RESEARCH_RECORDS = 4000  # Existing Lieux research input cap.


def _normalized(city, name):
    def normalize(text):
        value = unicodedata.normalize("NFKD", text).casefold()
        value = "".join(c for c in value if not unicodedata.combining(c))
        return " ".join(re.sub(r"[^a-z0-9]+", " ", value).split())
    return normalize(city), normalize(name)


def _identity(city, name):
    # Identical normalization and JSON identity convention as Lieux research.
    return sha256(json.dumps(list(_normalized(city, name)),
                             ensure_ascii=False).encode()).hexdigest()


def preview_handoff(state, public_places):
    validate_state(state)
    validate_public_places(public_places)
    public = {_normalized(place["city"], place["name"])
              for place in public_places["places"]}
    by_identity = defaultdict(list)
    held = Counter()
    active_identities = Counter()
    for entry in state["records"].values():
        row = entry["versions"][entry["latest_fingerprint"]]["record"]
        if row["source_obsolete"] is not True and row["city_hint"]:
            active_identities[_normalized(row["city_hint"], row["name_hint"])] += 1
    for uuid, entry in sorted(state["records"].items()):
        row = entry["versions"][entry["latest_fingerprint"]]["record"]
        if row["source_obsolete"] is True:
            held["source_obsolete"] += 1
            continue
        if row["source_obsolete"] is None:
            held["source_obsolescence_unknown"] += 1
            continue
        if not row["source_creator_names"] or not row["source_last_update"]:
            held["source_attribution_missing"] += 1
            continue
        city, name = row["city_hint"], row["name_hint"]
        if (city is None or row["insee_hint"] is None or not 2 <= len(city) <= 180
                or not 2 <= len(name) <= 180):
            held["source_identity_incomplete"] += 1
            continue
        sig = _normalized(city, name)
        if not all(sig) or sig[0] == sig[1]:
            held["source_identity_incomplete"] += 1
            continue
        if sig in public:
            held["already_public_identity"] += 1
            continue
        if active_identities[sig] > 1:
            held["multiple_source_ids_for_identity"] += 1
            continue
        # The same UUID may legitimately change names or municipalities. An
        # independent review must not silently overwrite an earlier identity.
        historical = {(_normalized(v["record"]["city_hint"], v["record"]["name_hint"]),
                       v["record"]["insee_hint"])
                      for v in entry["versions"].values()
                      if v["record"]["city_hint"] and v["record"]["insee_hint"]}
        if len(historical) > 1:
            held["source_identity_changed_requires_review"] += 1
            continue
        by_identity[sig].append((uuid, entry, row))

    records, provenance = [], {}
    for sig, items in sorted(by_identity.items()):
        if len(items) != 1:
            held["multiple_source_ids_for_identity"] += len(items)
            continue
        uuid, entry, row = items[0]
        city, name = row["city_hint"], row["name_hint"]
        key = _identity(city, name)
        records.append({"city": city, "venue": name, "status": "not_inspected_yet",
                        "observed_at": None, "public_eligible": False,
                        "gps_verified": False, "official_site_verified": False,
                        "historical_address_unverified": {
                            "postal_code": row["postal_code_hint"]}})
        provenance[key] = {"source_uuid": uuid, "insee_hint": row["insee_hint"],
                           "source_creator_names": list(row["source_creator_names"]),
                           "source_last_update": row["source_last_update"],
                           "last_seen": entry["last_seen"],
                           "source_fingerprint": entry["latest_fingerprint"],
                           "category_hint_only": "ferme-pedagogique", **FLAGS}
    if len(records) > MAX_RESEARCH_RECORDS:
        raise ValueError("datatourisme_handoff_capacity_requires_segmentation")
    return {"schema": SCHEMA, "research_input_preview": {
                "schema": "ptitesondes.place_review.v1", "records": records},
            "source_provenance": provenance,
            "summary": {"identities_stored": len(state["records"]),
                        "private_research_candidates": len(records),
                        "held": dict(sorted(held.items())), **FLAGS},
            "qualification_enabled": False, **FLAGS}
