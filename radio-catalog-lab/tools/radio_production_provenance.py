#!/usr/bin/env python3
"""Read-only provenance inventory for the unsigned production migration.

An inherited URL is a discovery hint, not evidence of ownership or permission.
No network, catalogue modification, signing or publication.
"""
import argparse
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from radio_daily_baseline_verify import strict_json, validate_shape
from radio_daily_v9_generator import digest, encode
from radio_daily_logo_maintenance import source_policy
from radio_production_artwork_audit import PRODUCTION_BASE
from radio_artwork_negative_evidence import reject_reason, social_link


def classify(url):
    if not url:
        return "rediscover_station_artwork"
    p = urlsplit(url)
    if (p.hostname == "raw.githubusercontent.com"
            and p.path.startswith("/Sarogal/Ondes-Catalogues/")):
        return "historical_mirror_rediscover"
    if social_link(url) or reject_reason("", url):
        return "social_source_held"
    policy = source_policy(url)
    return {"eligible": "legacy_external_recheck",
            "query_source_held": "legacy_query_held"}.get(policy, "unsafe_source_held")


def inventory(old, current):
    validate_shape(old)
    validate_shape(current)
    if current["release_sequence"] != old["release_sequence"] + 1:
        raise ValueError("unexpected migration sequence")
    previous = {s["go_station_id"]: s for s in old["stations"]}
    if set(previous) != {s["go_station_id"] for s in current["stations"]}:
        raise ValueError("migration identity mismatch")
    rows = []
    for s in current["stations"]:
        sid = s["go_station_id"]
        before = previous[sid]
        if (s["legacy_aliases"] != before["legacy_aliases"]
                or s["radio_browser_uuids"] != before["radio_browser_uuids"]
                or s["homepage"] != before["homepage"]):
            raise ValueError("migration source identity mismatch")
        prior, logo = before["logo"], s["logo"]
        if logo:
            if (not prior or prior["sha256"] != logo["sha256"]
                    or not logo["url"].startswith(PRODUCTION_BASE)):
                raise ValueError("migration logo mismatch")
            category = classify(prior["url"])
        else:
            category = "rediscover_station_artwork"
            if prior and not reject_reason(prior["sha256"]):
                raise ValueError("unexpected logo removal")
        rows.append({"station_id": sid, "homepage": s["homepage"],
                     "logo_sha256": logo["sha256"] if logo else None,
                     "prior_logo_sha256": prior["sha256"] if prior else None,
                     "prior_url": prior["url"] if prior else None,
                     "action": category,
                     "candidate_source": prior["url"] if category == "legacy_external_recheck" else None,
                     "official_source_verified": False,
                     "rights_verified": False})
    return {"schema_version":1, "source_sequence":old["release_sequence"],
            "candidate_sequence":current["release_sequence"],
            "counts":dict(sorted(Counter(r["action"] for r in rows).items())),
            "records":rows, "publication_allowed":False}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--candidate", type=Path, required=True)
    p.add_argument("--report", type=Path, required=True)
    a = p.parse_args()
    if any(not 0 < path.stat().st_size <= 10485760 for path in (a.source,a.candidate)):
        raise ValueError("oversized input")
    old, new = a.source.read_bytes(), a.candidate.read_bytes()
    report = inventory(strict_json(old), strict_json(new))
    report.update(source_sha256=digest(old), candidate_sha256=digest(new))
    with a.report.open("xb") as f:
        f.write(encode(report))
    print("RADIO_PRODUCTION_PROVENANCE", report["counts"])


if __name__ == "__main__":
    main()
