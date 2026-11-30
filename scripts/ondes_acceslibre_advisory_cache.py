"""Shared, bounded Acceslibre advisory cache; NEVER publication evidence.

A caller supplies requested venue identities and a trusted export stream.
The snapshot contains only selected public directory fields, no event or
approval data. Missing, stale, malformed or ambiguous entries cannot be
used as a location. Every consumer must independently verify a venue.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import re

from proof import norm

SCHEMA = "ondes.acceslibre.advisory-cache.v1"
SOURCE = "acceslibre-national-export"
MAX_AGE_DAYS = 7
MAX_TARGETS = 10000
MAX_BYTES = 8_000_000
FIELDS = ("id", "name", "commune", "postal_code", "code_insee",
          "numero", "voie", "latitude", "longitude", "site_internet")


def _identity(name, city, postcode):
    if (not all(isinstance(s, str) and 0 < len(s) <= 250 and s.strip()
                for s in (name, city))
            or not isinstance(postcode, str) or not re.fullmatch(r"[0-9]{5}", postcode)):
        return None
    n, c = norm(name), norm(city)
    return (n, c, postcode) if n and c else None


def _key(identity):
    return hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()


def _project(row):
    """Retain only a small fixed list of string fields from the CSV."""
    result = {}
    for field in FIELDS:
        value = row.get(field)
        if value is None:
            value = ""
        if (not isinstance(value, str) or len(value) > 1024
                or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)):
            return None
        result[field] = value
    return result


def _valid_hint(row, identity):
    if not isinstance(row, dict) or set(row) != set(FIELDS) or _project(row) != row:
        return False
    if (_identity(row["name"], row["commune"], row["postal_code"]) != identity
            or not row["id"].strip() or len(row["id"]) > 100
            or not re.fullmatch(r"(?:[0-9]{5}|2[AB][0-9]{3})", row["code_insee"])):
        return False
    try:
        lat, lon = float(row["latitude"]), float(row["longitude"])
    except (ValueError, OverflowError):
        return False
    return (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90
            and -180 <= lon <= 180 and (lat, lon) != (0, 0))


def build(targets, rows, day):
    """Scan once; retain at most one row or one ambiguity marker per target."""
    if type(day) is not dt.date:
        raise ValueError("invalid advisory date")
    requested = set()
    for target in targets:
        if not isinstance(target, (tuple, list)) or len(target) != 3:
            raise ValueError("invalid advisory target")
        identity = _identity(*target)
        if identity is None:
            raise ValueError("invalid advisory identity")
        requested.add(identity)
        if len(requested) > MAX_TARGETS:
            raise ValueError("advisory target cap exceeded")
    entries = {}
    count = 0
    for row in rows:
        count += 1
        if not isinstance(row, dict):
            continue
        identity = _identity(row.get("name"), row.get("commune"), row.get("postal_code"))
        if identity not in requested:
            continue
        key = _key(identity)
        old = entries.get(key)
        if old is not None and old["status"] == "ambiguous":
            continue
        projected = _project(row)
        if projected is None or (old is not None and old.get("row") != projected):
            entries[key] = {"identity": list(identity), "status": "ambiguous"}
        else:
            # Preserve even invalid coordinates until the full stream is read,
            # so a competing row cannot disappear merely for lacking a point.
            entries[key] = {"identity": list(identity), "status": "candidate",
                            "row": projected}
    for key, entry in list(entries.items()):
        if entry["status"] == "candidate":
            if _valid_hint(entry["row"], tuple(entry["identity"])):
                entry["status"] = "hint"
            else:
                entries[key] = {"identity": entry["identity"], "status": "unusable"}
    report = {"schema": SCHEMA, "source": SOURCE, "day": day.isoformat(),
              "targets": len(requested), "rows_scanned": count,
              "entries": entries, "publication_ready": False,
              "independent_recheck_required": True, "public_writes": 0}
    if len(json.dumps(report, ensure_ascii=False).encode("utf-8")) > MAX_BYTES:
        raise ValueError("advisory cache size cap exceeded")
    return report


def lookup(report, name, city, postcode, today):
    """Return a copy of one fresh raw directory hint, never a proof."""
    identity = _identity(name, city, postcode)
    if identity is None or type(today) is not dt.date or not isinstance(report, dict):
        return None
    try:
        day = dt.date.fromisoformat(report["day"])
        if (report.get("schema") != SCHEMA or report.get("source") != SOURCE
                or report.get("publication_ready") is not False
                or report.get("independent_recheck_required") is not True
                or type(report.get("public_writes")) is not int or report["public_writes"] != 0
                or not 0 <= (today - day).days <= MAX_AGE_DAYS
                or not isinstance(report.get("entries"), dict)
                or len(report["entries"]) > MAX_TARGETS):
            return None
        entry = report["entries"].get(_key(identity))
        if (not isinstance(entry, dict) or entry.get("status") != "hint"
                or entry.get("identity") != list(identity)
                or not _valid_hint(entry.get("row"), identity)):
            return None
        return dict(entry["row"])
    except (ValueError, KeyError, TypeError, OverflowError):
        return None


def load(path):
    """Optional local cache; corrupt or oversized input cannot halt discovery."""
    try:
        path = Path(path)
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= MAX_BYTES:
            return {}
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return {}
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
        return {}
