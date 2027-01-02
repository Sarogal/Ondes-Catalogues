"""Private atomic TeachingFarm observation memory; no publication pathway.

Use the same private state/output separation as other P'tites Ondes research
jobs. The production workflow is deliberately not connected here. A caller
must serialize cycles (one private state writer) and persist the output
before scheduling the next cycle. No source or catalogue deletion.
"""
import argparse
from datetime import date
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tempfile
from uuid import UUID

from ptitesondes_datatourisme_family_place_discovery import (
    FLAGS, SCHEMA as BATCH_SCHEMA, PAGE_SIZE, MAX_PAGE, MAX_PAGES,
    fetch_page, scan,
)

SCHEMA = "ptitesondes.datatourisme_teaching_farm_memory.v1"
MAX_IDENTITIES = 12000
MAX_VERSIONS_PER_IDENTITY = 32
MAX_STATE_BYTES = 16_000_000
KEY_ENV = "PTITESONDES_DATATOURISME_API_KEY"
ROW_FIELDS = {"source_uuid", "name_hint", "city_hint", "postal_code_hint",
              "insee_hint", "source_creator_names", "source_last_update",
              "source_obsolete", "category_hint_only", "kind", *FLAGS}
BATCH_FIELDS = {"schema", "requested_start_page", "start_page",
                "recovered_from_shrink", "requests_used", "pages_examined", "next_page",
                "total", "rows_examined", "records", *FLAGS}
STATE_FIELDS = {"schema", "next_page", "sequence", "last_observed_day",
                "records", *FLAGS}


def _day(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("invalid_datatourisme_observation_day")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError("invalid_datatourisme_observation_day") from None


def _safe_text(value, limit=180):
    return (isinstance(value, str) and 1 <= len(value) <= limit
            and value == value.strip()
            and all(ord(c) >= 32 and ord(c) != 127 for c in value))


def _uuid(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except (ValueError, AttributeError):
        return False


def _flags(doc):
    return (isinstance(doc, dict)
            and all(doc.get(k) is False for k in FLAGS if k != "public_writes")
            and type(doc.get("public_writes")) is int and doc["public_writes"] == 0)


def _row(row):
    if (not _flags(row) or set(row) != ROW_FIELDS
            or not _uuid(row["source_uuid"])
            or row["kind"] != "permanent_place"
            or row["category_hint_only"] != "ferme-pedagogique"
            or not _safe_text(row["name_hint"])):
        raise ValueError("invalid_private_datatourisme_row")
    city, postcode, insee = (row["city_hint"], row["postal_code_hint"], row["insee_hint"])
    creators = row["source_creator_names"]
    if ((city is not None and not _safe_text(city))
            or ((city is None) != (insee is None))
            or (postcode is not None and (city is None or not isinstance(postcode, str)
                                          or not re.fullmatch(r"\d{5}", postcode)))
            or (insee is not None and (not isinstance(insee, str)
                                       or not re.fullmatch(r"(?:\d{5}|2[AB]\d{3})", insee)))
            or not isinstance(creators, list) or len(creators) > 30
            or any(not _safe_text(c) for c in creators)
            or creators != sorted(set(creators))
            or (row["source_obsolete"] is not None
                and type(row["source_obsolete"]) is not bool)):
        raise ValueError("invalid_private_datatourisme_row")
    if row["source_last_update"] is not None:
        _day(row["source_last_update"])


def _fingerprint(row):
    return sha256(json.dumps(row, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")).hexdigest()


def initial_state():
    return {"schema": SCHEMA, "next_page": 1, "sequence": 0,
            "last_observed_day": None, "records": {}, **FLAGS}


def validate_state(state):
    if (not _flags(state) or set(state) != STATE_FIELDS or state["schema"] != SCHEMA
            or type(state["next_page"]) is not int or not 1 <= state["next_page"] <= MAX_PAGE
            or type(state["sequence"]) is not int or state["sequence"] < 0
            or not isinstance(state["records"], dict) or len(state["records"]) > MAX_IDENTITIES):
        raise ValueError("invalid_private_datatourisme_state")
    if state["sequence"] == 0:
        if state != initial_state():
            raise ValueError("invalid_initial_datatourisme_state")
        return
    last_day = _day(state["last_observed_day"])
    for key, entry in state["records"].items():
        if (not _uuid(key) or not isinstance(entry, dict)
                or set(entry) != {"first_seen", "last_seen", "latest_fingerprint", "versions"}):
            raise ValueError("invalid_private_datatourisme_identity")
        first, last = _day(entry["first_seen"]), _day(entry["last_seen"])
        versions, latest = entry["versions"], entry["latest_fingerprint"]
        if (not first <= last <= last_day or not isinstance(versions, dict)
                or not 1 <= len(versions) <= MAX_VERSIONS_PER_IDENTITY
                or not isinstance(latest, str) or latest not in versions):
            raise ValueError("invalid_private_datatourisme_identity")
        begins, ends = [], []
        for fingerprint, version in versions.items():
            if (not isinstance(version, dict)
                    or set(version) != {"first_seen", "last_seen", "record"}):
                raise ValueError("invalid_private_datatourisme_version")
            row = version["record"]
            _row(row)
            vf, vl = _day(version["first_seen"]), _day(version["last_seen"])
            if (row["source_uuid"] != key or fingerprint != _fingerprint(row)
                    or not first <= vf <= vl <= last):
                raise ValueError("invalid_private_datatourisme_version")
            begins.append(vf)
            ends.append(vl)
        if (min(begins) != first or max(ends) != last
                or versions[latest]["last_seen"] != entry["last_seen"]):
            raise ValueError("invalid_private_datatourisme_history")


def validate_batch(batch, expected_page):
    if (not _flags(batch) or set(batch) != BATCH_FIELDS or batch["schema"] != BATCH_SCHEMA
            or any(type(batch[k]) is not int for k in
                   ("requested_start_page", "start_page", "next_page", "total",
                    "requests_used", "pages_examined", "rows_examined"))
            or type(batch["recovered_from_shrink"]) is not bool
            or batch["requested_start_page"] != expected_page
            or not 1 <= expected_page <= MAX_PAGE
            or not 0 <= batch["total"] <= MAX_PAGE * PAGE_SIZE
            or not 1 <= batch["pages_examined"] <= MAX_PAGES
            or not isinstance(batch["records"], list)):
        raise ValueError("invalid_private_datatourisme_batch")
    total = batch["total"]
    last = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    start = batch["start_page"]
    recovered = batch["recovered_from_shrink"]
    if (batch["requests_used"] != batch["pages_examined"] + int(recovered)
            or not 1 <= batch["requests_used"] <= MAX_PAGES
            or (recovered and (start != 1 or expected_page <= last))
            or (not recovered and start != expected_page)):
        raise ValueError("invalid_private_datatourisme_cursor_recovery")
    end = start + batch["pages_examined"] - 1
    expected_count = min(total, end * PAGE_SIZE) - min(total, (start - 1) * PAGE_SIZE)
    if (end > last or batch["next_page"] != (1 if end == last else end + 1)
            or len(batch["records"]) != expected_count
            or batch["rows_examined"] != expected_count):
        raise ValueError("incomplete_private_datatourisme_batch")
    previous = ""
    for row in batch["records"]:
        _row(row)
        if row["source_uuid"] <= previous:
            raise ValueError("unordered_private_datatourisme_batch")
        previous = row["source_uuid"]


def advance(state, batch, today):
    """Return a new state plus anonymous counters; never mutate the input."""
    validate_state(state)
    day = _day(today).isoformat()
    if state["last_observed_day"] is not None and day < state["last_observed_day"]:
        raise ValueError("datatourisme_observation_clock_regressed")
    validate_batch(batch, state["next_page"])
    records = dict(state["records"])
    new_ids = new_versions = 0
    for row in batch["records"]:
        key, fingerprint = row["source_uuid"], _fingerprint(row)
        old = records.get(key)
        if old is None:
            new_ids += 1
            old = {"first_seen": day, "versions": {}}
        versions = dict(old["versions"])
        if fingerprint not in versions:
            new_versions += 1
            versions[fingerprint] = {"first_seen": day, "last_seen": day,
                                     "record": json.loads(json.dumps(row))}
        else:
            versions[fingerprint] = {**versions[fingerprint], "last_seen": day}
        if len(versions) > MAX_VERSIONS_PER_IDENTITY:
            raise ValueError("datatourisme_version_capacity_requires_review")
        records[key] = {"first_seen": old["first_seen"], "last_seen": day,
                        "latest_fingerprint": fingerprint, "versions": versions}
    if len(records) > MAX_IDENTITIES:
        raise ValueError("datatourisme_identity_capacity_requires_review")
    next_state = {**state, "next_page": batch["next_page"],
                  "sequence": state["sequence"] + 1, "last_observed_day": day,
                  "records": records}
    validate_state(next_state)
    summary = {"rows_examined": batch["rows_examined"],
               "requests_used": batch["requests_used"],
               "recovered_from_shrink": batch["recovered_from_shrink"],
               "new_identities": new_ids,
               "new_versions": new_versions, "identities_stored": len(records),
               "next_page": next_state["next_page"],
               "explicit_obsolete_latest": sum(
                   entry["versions"][entry["latest_fingerprint"]]["record"]["source_obsolete"] is True
                   for entry in records.values()),
               **FLAGS}
    return next_state, summary


def read_state(path):
    path = Path(path)
    if path.is_symlink():
        raise ValueError("private_datatourisme_state_symlink")
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_STATE_BYTES + 1)
    except FileNotFoundError:
        return initial_state()
    if len(raw) > MAX_STATE_BYTES:
        raise ValueError("datatourisme_state_capacity_requires_review")
    state = json.loads(raw)
    validate_state(state)
    return state


def write_state(path, state):
    validate_state(state)
    payload = (json.dumps(state, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":")) + "\n").encode("utf-8")
    if len(payload) > MAX_STATE_BYTES:
        raise ValueError("datatourisme_state_capacity_requires_review")
    path = Path(path)
    if path.is_symlink():
        raise ValueError("private_datatourisme_state_symlink")
    # Same-directory temporary file, fsync, then atomic replacement.
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".datatourisme-",
                                         delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def run_private_cycle(previous_path, output_path, today, *, fetch, budget=MAX_PAGES):
    """A complete batch and its cursor are written together or neither is."""
    state = read_state(previous_path)
    day = _day(today).isoformat()
    if state["last_observed_day"] is not None and day < state["last_observed_day"]:
        raise ValueError("datatourisme_observation_clock_regressed")
    batch = scan(state["next_page"], fetch=fetch, budget=budget)
    next_state, summary = advance(state, batch, day)
    write_state(output_path, next_state)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--date", required=True)
    parser.add_argument("--confirmation", required=True,
                        choices=["execute-one-private-teaching-farm-cycle"])
    parser.add_argument("--pages", type=int, default=1, choices=range(1, MAX_PAGES + 1))
    args = parser.parse_args()
    key = os.environ.get(KEY_ENV)
    if not key:
        parser.exit(2, "datatourisme_api_key_not_configured\n")
    try:
        summary = run_private_cycle(args.previous, args.output, args.date,
                                    fetch=lambda page: fetch_page(page, key), budget=args.pages)
    except (OSError, ValueError, UnicodeError, RecursionError):
        parser.exit(1, "private_datatourisme_cycle_failed_no_commit\n")
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
