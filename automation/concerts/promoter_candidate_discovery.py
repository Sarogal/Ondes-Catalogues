#!/usr/bin/env python3
"""Archive corroborated producer cards as PRIVATE discovery claims.

The daily feedback state is not an approval. A current index must still
contain the exact earlier reviewed card; the detail must have been read
successfully and agree with the date, bill and place. No network here.
Repeated delivery of the same detail read is not a new observation.
No source authority, genre, coordinates or published concert is created.
"""
from __future__ import annotations

import argparse
from collections import Counter
import datetime as dt
import json
import os
from pathlib import Path
import tempfile
from zoneinfo import ZoneInfo

import intake_archive
import promoter_research_handoff as handoff
import promoter_agendas as promoter

SOURCE = "promoter_official_base_review"


def archive_id(nomination):
    return nomination["candidateId"].replace("producer-research:", "producer-observation:", 1)


def build(registry, state, catalogue, today):
    if (registry.get("schema") != intake_archive.SCHEMA
            or not isinstance(registry.get("items"), dict)):
        raise ValueError("Invalid concert registry")
    nominations = handoff.nominations(state, today)
    items = registry["items"]
    candidates, skipped = [], Counter()
    snapshot = state["sources"].get("producer", {}).get("snapshot") or {}
    # Recompare to the current catalogue: the same-day saved report may
    # precede an intervening publication. Do NOT convert a partial existing
    # bill into a new concert. Keep the existing research-only overlay.
    if nominations:
        reviewed = promoter.coverage(snapshot, catalogue, registry)
        rows = {r["sourceUrl"]: r for r in reviewed["rows"]}
        published_sources = {(e.get("date"), e.get("officialUrl"))
                             for e in catalogue["events"]}
    else:
        rows, published_sources = {}, set()
    for nom in nominations:
        url = nom["sourceHint"]
        row = rows[url]
        if (row.get("exactCatalogueTitleHints") or row.get("headlinerOnlyHints")
                or (nom["date"], url) in published_sources):
            skipped["published_or_partial_bill"] += 1
            continue
        if (not nom.get("venue") or not nom.get("city")
                or row.get("cityConflictHints") or any(
                    x.get("cityDiffers") for x in row.get("privateReviewHints", []))):
            skipped["unresolved_place"] += 1
            continue
        cid = archive_id(nom)
        old = items.get(cid)
        if old is not None:
            if old.get("status", "pending_review") != "pending_review":
                skipped["already_decided"] += 1
                continue
            prior = old.get("candidate") or {}
            if (prior.get("source") != SOURCE or prior.get("sourceUrl") != url
                    or prior.get("date") != nom["date"]):
                raise ValueError("Producer archive ID collision")
            if prior.get("detailReadOn", "") >= nom["detailReadOn"]:
                skipped["same_or_older_detail"] += 1
                continue
        # The URL is the producer's announcement, not a registered venue
        # origin. Existing independent site/location/genre gates still apply.
        candidates.append({
            **{k: nom[k] for k in ("date", "name", "leadArtist", "venue", "city",
                                    "detailReadOn", "indexObservedOn")},
            "candidateId": cid, "source": SOURCE, "sourcePage": promoter.BASE,
            "sourceUrl": url, "eventDetailUrl": url,
            "reviewBucket": "producer_research_only", "classification": [],
            "sourceAuthorityVerified": False, "officialDetailFound": False,
            "genreToConfirm": True, "lineupToConfirm": True,
            "venueAddressToVerify": True, "coordinatesToVerify": True,
            "possibleExistingConcert": False,
            "publicationAllowed": False, "reviewRequired": True,
            "sourceConfidence": "Concordant producer index and detail; "
                                "independent venue, identity and genre review required",
        })
    return {
        "schema": intake_archive.DISCOVERY_SCHEMA,
        "asOf": today.isoformat(),
        "publicationAllowed": False, "automaticPublication": False,
        "triageCounts": dict(Counter(c["reviewBucket"] for c in candidates)),
        "candidates": candidates, "skipped": dict(sorted(skipped.items())),
    }


def apply(registry, state, catalogue, today, now):
    report = build(registry, state, catalogue, today)
    if not report["candidates"]:
        return registry, {"added": 0, "seenAgain": 0}
    return intake_archive.merge(registry, dict(report, generatedAt=now), now)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", required=True, type=Path)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--catalogue", required=True, type=Path)
    args = parser.parse_args()
    if len({p.resolve() for p in (args.registry, args.state, args.catalogue)}) != 3:
        raise ValueError("Private and public paths must be separate")
    today = dt.datetime.now(ZoneInfo("Europe/Paris")).date()
    registry = json.loads(args.registry.read_text(encoding="utf-8"))
    state = handoff.cycle.load_state(args.state)
    catalogue = json.loads(args.catalogue.read_text(encoding="utf-8"))
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    result, totals = apply(registry, state, catalogue, today, now)
    if result is not registry:
        fd, tmp = tempfile.mkstemp(prefix=".producer-registry-", dir=args.registry.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(result, file, ensure_ascii=False, sort_keys=True, indent=2)
                file.write("\n")
            os.replace(tmp, args.registry)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    print("Producer private discovery archived; no approval:", {
        k: totals[k] for k in ("added", "seenAgain")})


if __name__ == "__main__":
    main()
