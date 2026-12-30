"""Reviewed festival membership, and human-maintained sourced artist facts.

Membership is attached to the archived artist name, not a homonymous external
identity. The separately committed manual facts are never written by collectors.
"""
import re
from collections import defaultdict
from copy import deepcopy
from itertools import chain

from automation.concerts import music_specialized_archive_admissions as specialized

from automation.concerts.festival_music_encyclopedia import (
    licensed_archive_observations, stable_name_key, name_key, website, date, mbid,
)

SCHEMA = "grossesondes.music.manual-editorial-profiles.v1"
ADMISSION_SCHEMA = "grossesondes.music.manual-editorial-admissions.v1"
ADMISSION_FIELD = "manualEditorialAdmissions"
FIELDS = {"officialName", "genres", "country", "city", "wikidataId", "musicbrainzId",
          "officialWebsite", "activityStatus"}


def membership(archive, today):
    sources = defaultdict(set)
    labels = defaultdict(set)
    for label, obs in chain(licensed_archive_observations(archive, today),
                            specialized.observations(archive, today)):
        ident = stable_name_key(label)
        sources[ident].add(obs["slug"])
        labels[ident].add(label)
    result = {ident: {"name": sorted(labels[ident])[0],
                    "membership": {"status": "included",
                                   "basis": "validated_festival_archives",
                                   "festivals": sorted(sources[ident])}}
            for ident in sorted(labels)}
    if archive is None or ADMISSION_FIELD not in archive:
        return result
    doc = archive[ADMISSION_FIELD]
    if (not isinstance(doc, dict) or set(doc) != {"schema", "admissions"}
            or doc["schema"] != ADMISSION_SCHEMA
            or not isinstance(doc["admissions"], dict)
            or len(doc["admissions"]) > 50000):
        raise ValueError("Invalid manual admissions registry")
    for ident, entry in doc["admissions"].items():
        if (not isinstance(entry, dict)
                or set(entry) != {"name", "reviewedAt", "sources"}
                or not name_key(entry["name"]) or stable_name_key(entry["name"]) != ident
                or not valid_manual_membership({"status": "included",
                    "basis": "manual_editorial_decision", "reviewedAt": entry["reviewedAt"],
                    "sources": entry["sources"]}, today)):
            raise ValueError("Invalid manual admission")
        # A reviewed festival already proves membership; never duplicate it.
        if ident not in result:
            result[ident] = {"name": entry["name"], "membership": {
                "status": "included", "basis": "manual_editorial_decision",
                "reviewedAt": entry["reviewedAt"], "sources": list(entry["sources"])}}
    return result


def valid_manual_membership(value, today):
    return (isinstance(value, dict)
            and set(value) == {"status", "basis", "reviewedAt", "sources"}
            and value["status"] == "included" and value["basis"] == "manual_editorial_decision"
            and bool(date(value["reviewedAt"])) and value["reviewedAt"] <= today.isoformat()
            and isinstance(value["sources"], list) and 1 <= len(value["sources"]) <= 10
            and all(website(url) for url in value["sources"]))


def manual_profiles(archive, members, today):
    """Validate independent facts. Each fact requires its own URL(s) and date."""
    if archive is None or "manualEditorialProfiles" not in archive:
        return {}
    doc = archive["manualEditorialProfiles"]
    if (not isinstance(doc, dict) or set(doc) != {"schema", "profiles"}
            or doc["schema"] != SCHEMA or not isinstance(doc["profiles"], dict)
            or len(doc["profiles"]) > 50000):
        raise ValueError("Invalid manual profile registry")
    result = {}
    seen_ids = set()
    for ident, entry in doc["profiles"].items():
        if (ident not in members or not isinstance(entry, dict)
                or set(entry) != {"archiveName", "facts"}
                or stable_name_key(entry["archiveName"]) != ident
                or not isinstance(entry["facts"], dict) or not entry["facts"]
                or not set(entry["facts"]) <= FIELDS):
            raise ValueError("Invalid manual artist reference")
        for field, fact in entry["facts"].items():
            if (not isinstance(fact, dict) or set(fact) != {"value", "sources", "reviewedAt"}
                    or not date(fact["reviewedAt"]) or fact["reviewedAt"] > today.isoformat()
                    or not isinstance(fact["sources"], list) or not 1 <= len(fact["sources"]) <= 10
                    or not all(website(url) for url in fact["sources"])):
                raise ValueError("Missing or invalid manual provenance")
            value = fact["value"]
            if field == "genres":
                valid = (isinstance(value, list) and 1 <= len(value) <= 20
                         and all(name_key(v) for v in value)
                         and len({name_key(v) for v in value}) == len(value))
            elif field == "musicbrainzId":
                valid = bool(mbid(value))
            elif field == "wikidataId":
                valid = isinstance(value, str) and bool(re.fullmatch(r"Q[1-9][0-9]{0,15}", value))
            elif field == "officialWebsite":
                valid = bool(website(value))
            else:
                valid = bool(name_key(value))
            if not valid:
                raise ValueError("Invalid manual artist fact")
            if field in {"musicbrainzId", "wikidataId"}:
                if (field, value) in seen_ids:
                    raise ValueError("Manual external identifier assigned to multiple names")
                seen_ids.add((field, value))
        result[ident] = deepcopy(entry)
    return result


def search_names(archive, today):
    """Public archive names only; no private registry data sent to third parties."""
    return [row["name"] for row in membership(archive, today).values()]


def rotating_names(names, day, slot, limit=6):
    """Bounded, deterministic coverage across the existing three scan slots."""
    if type(slot) is not int or slot not in (0, 1, 2) or not 1 <= limit <= 6:
        raise ValueError("Invalid editorial research slot")
    pool = sorted({n for n in names if name_key(n)}, key=lambda n: (name_key(n), n))
    if not pool:
        return []
    start = ((day.toordinal() * 3 + slot) * limit) % len(pool)
    return [pool[(start + i) % len(pool)] for i in range(min(limit, len(pool)))]
