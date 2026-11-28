#!/usr/bin/env python3
"""Create unsigned production seed and provenance report; no write to Git ref."""
import argparse
import base64
import copy
import hashlib
import re
from pathlib import Path
from datetime import datetime, timezone

from radio_daily_baseline_verify import verify_baseline, validate_shape
from radio_daily_v9_generator import encode, digest
from radio_production_artwork_audit import qualify, LAB_KEY_ID, PRODUCTION_BASE
from radio_daily_logo_plan import EXTENSIONS
from radio_artwork_negative_evidence import REJECTED_DIGESTS
from radio_daily_logo_maintenance import official_source, SOURCE_PREFIX


def prepare(doc, objects, *, source_sha, timestamp):
    validate_shape(doc)
    if not re.fullmatch(r"[0-9a-f]{64}", source_sha):
        raise ValueError("invalid source SHA")
    date = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    prior_date = datetime.fromisoformat(doc["generated_at"].replace("Z", "+00:00"))
    if date.tzinfo is None or date.utcoffset() != timezone.utc.utcoffset(date) or date < prior_date:
        raise ValueError("invalid production timestamp")
    audit = qualify(doc, objects)
    result = copy.deepcopy(doc)
    approved = {r["station_id"]: r for r in audit["references"]}
    rejected = {r["station_id"]: r for r in audit["rejected_references"]}
    provenance = []
    removed = []
    for before, after in zip(doc["stations"], result["stations"], strict=True):
        sid = before["go_station_id"]
        logo = before["logo"]
        if logo is None:
            continue
        source = official_source(before)
        provenance.append({"station_id": sid, "sha256": logo["sha256"],
                           "prior_url": logo["url"], "prior_maintenance_source": source,
                           "rights_status": "unreviewed"})
        if sid in rejected:
            if logo["sha256"] not in REJECTED_DIGESTS:
                raise ValueError("ambiguous artwork rejection needs review: " + sid)
            after["logo"] = None
            after["editorial"]["evidence_refs"] = [
                ref for ref in after["editorial"]["evidence_refs"] if not ref.startswith(SOURCE_PREFIX)]
            removed.append(sid)
            continue
        entry = approved[sid]
        expected_url = PRODUCTION_BASE + logo["sha256"] + "." + EXTENSIONS[logo["mime_type"]]
        if entry["production_url"] != expected_url:
            raise ValueError("unexpected production path")
        after["logo"]["url"] = expected_url
        # Do not fabricate official provenance for an inherited legacy URL.
        # Keep original source in a separate immutable migration evidence file.
    result["release_sequence"] = doc["release_sequence"] + 1
    result["generated_at"] = timestamp
    validate_shape(result)
    # Assert that the complete catalog is reversible using only authorized edits.
    reversed_doc = copy.deepcopy(result)
    reversed_doc["release_sequence"] = doc["release_sequence"]
    reversed_doc["generated_at"] = doc["generated_at"]
    for before, after in zip(doc["stations"], reversed_doc["stations"], strict=True):
        if before["go_station_id"] in removed:
            after["editorial"]["evidence_refs"] = before["editorial"]["evidence_refs"]
            if after["logo"] is not None:
                raise ValueError("bad removal")
            after["logo"] = before["logo"]
        elif before["logo"] is not None:
            after["logo"]["url"] = before["logo"]["url"]
    if reversed_doc != doc:
        raise ValueError("unexpected seed delta")
    raw = encode(result)
    report = {"source_sequence": doc["release_sequence"], "source_sha256": source_sha,
              "seed_sequence": result["release_sequence"], "seed_sha256": digest(raw),
              "seed_length": len(raw), "station_count": len(result["stations"]),
              "tombstone_count": len(result["tombstones"]),
              "active_count": sum(s["status"]["state"] == "active" for s in result["stations"]),
              "quarantined_count": sum(s["status"]["state"] == "quarantined" for s in result["stations"]),
              "logo_references": len(approved), "distinct_logos": audit["eligible_distinct_count"],
              "removed_logo_station_ids": removed, "original_sources": provenance,
              "source_provenance_requires_maintenance_integration": True,
              "rights_review_required": True, "publication_allowed": False,
              "signed": False}
    return raw, report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rehearsal", type=Path, required=True)
    p.add_argument("--expected-sha", required=True)
    p.add_argument("--expected-sequence", type=int, required=True)
    p.add_argument("--lab-public-key", required=True)
    p.add_argument("--timestamp", required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    key = base64.b64decode(a.lab_public_key, validate=True)
    if len(key) != 32 or "radio-lab-" + hashlib.sha256(key).hexdigest()[:24] != LAB_KEY_ID:
        raise ValueError("unexpected laboratory public key")
    if not re.fullmatch(r"[0-9a-f]{64}", a.expected_sha):
        raise ValueError("invalid source hash")
    pointer = a.rehearsal / "pointer.json"
    body = a.rehearsal / "releases" / (a.expected_sha + ".json")
    if not 0 < pointer.stat().st_size <= 16384 or not 0 < body.stat().st_size <= 10485760:
        raise ValueError("input exceeds limits")
    doc = verify_baseline(pointer.read_bytes(), body.read_bytes(),
                          expected_sha=a.expected_sha, expected_sequence=a.expected_sequence,
                          public_key=a.lab_public_key, key_id=LAB_KEY_ID)
    raw, report = prepare(doc, a.rehearsal / "objects" / "sha256",
                          source_sha=a.expected_sha, timestamp=a.timestamp)
    a.out.mkdir(parents=True, exist_ok=False)
    (a.out / "unsigned-catalogue.json").write_bytes(raw)
    (a.out / "migration-report.json").write_bytes(encode(report))
    print("RADIO_UNSIGNED_PRODUCTION_SEED", {k:v for k,v in report.items() if k != "original_sources"})


if __name__ == "__main__":
    main()
