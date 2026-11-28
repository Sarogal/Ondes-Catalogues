#!/usr/bin/env python3
"""Offline production artwork qualification. No network, signing or publication."""
import argparse
import base64
import hashlib
import json
from pathlib import Path

from radio_daily_baseline_verify import verify_baseline
from radio_daily_logo_plan import EXTENSIONS
from radio_artwork_negative_evidence import reject_reason, confirmed_logo_removals
from radio_catalog_logo_pilot_probe import decode_image, MAX_LOGO_BYTES

LAB_KEY_ID = "radio-lab-63c5d2d1105b457c56f83baf"
PRODUCTION_BASE = ("https://raw.githubusercontent.com/Sarogal/Ondes-Catalogues/"
                   "refs/heads/radio-catalog-production/objects/sha256/")


def qualify(doc, objects):
    """All referenced objects must match exact signed descriptors; no URL fetch."""
    verified = {}
    references = []
    rejected = []
    for station in doc["stations"]:
        logo = station.get("logo")
        if logo is None:
            continue
        sha = logo["sha256"]
        if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            raise ValueError("invalid artwork digest")
        filename = sha + "." + EXTENSIONS[logo["mime_type"]]
        expected = (logo["mime_type"], logo["width"], logo["height"], logo["byte_size"])
        if sha not in verified:
            path = objects / filename
            if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= MAX_LOGO_BYTES:
                raise ValueError("missing or oversized object: " + filename)
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != sha:
                raise ValueError("artwork digest mismatch: " + filename)
            mime, width, height = decode_image(data)
            verified[sha] = (mime, width, height, len(data))
        if verified[sha] != expected or logo["asset_id"] != "sha256:" + sha:
            raise ValueError("artwork descriptor mismatch: " + filename)
        reason = reject_reason(sha, logo["url"])
        if reason:
            rejected.append({"station_id": station["go_station_id"], "sha256": sha,
                             "reason": reason, "recommended_action": "replace_with_verified_logo_or_null"})
            continue
        references.append({"station_id": station["go_station_id"],
                           "source_url": logo["url"], "sha256": sha,
                           "production_url": PRODUCTION_BASE + filename})
    return {"reference_count": len(references), "distinct_count": len(verified),
            "missing_logo_count": len(doc["stations"]) - len(references) - len(rejected),
            "rejected_references": rejected, "rejected_count": len(rejected),
            "confirmed_logo_removals": confirmed_logo_removals(doc),
            "eligible_distinct_count": len({r["sha256"] for r in references}),
            "references": references, "publication_allowed": False,
            "rights_review_required": True}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rehearsal", type=Path, required=True)
    p.add_argument("--expected-sha", required=True)
    p.add_argument("--expected-sequence", type=int, required=True)
    p.add_argument("--lab-public-key", required=True, help="Trusted PUBLIC key only")
    p.add_argument("--report", type=Path, required=True)
    a = p.parse_args()
    key = base64.b64decode(a.lab_public_key, validate=True)
    if len(key) != 32 or "radio-lab-" + hashlib.sha256(key).hexdigest()[:24] != LAB_KEY_ID:
        raise ValueError("unexpected lab trust anchor")
    if len(a.expected_sha) != 64 or any(c not in "0123456789abcdef" for c in a.expected_sha):
        raise ValueError("invalid expected catalogue digest")
    pointer = a.rehearsal / "pointer.json"
    body = a.rehearsal / "releases" / (a.expected_sha + ".json")
    if not 0 < pointer.stat().st_size <= 16384 or not 0 < body.stat().st_size <= 10485760:
        raise ValueError("invalid catalogue input size")
    doc = verify_baseline(pointer.read_bytes(), body.read_bytes(),
                          expected_sha=a.expected_sha, expected_sequence=a.expected_sequence,
                          public_key=a.lab_public_key, key_id=LAB_KEY_ID)
    result = qualify(doc, a.rehearsal / "objects" / "sha256")
    result.update(sequence=a.expected_sequence, catalogue_sha256=a.expected_sha,
                  source_signature_verified=True)
    with a.report.open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print("RADIO_PRODUCTION_ARTWORK_OFFLINE_OK", result["reference_count"], result["distinct_count"])


if __name__ == "__main__":
    main()
