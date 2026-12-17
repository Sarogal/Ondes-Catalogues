"""Bounded read-only producer coverage probe; no registry or catalogue writes."""
import argparse
import datetime as dt
import json
import hashlib
from pathlib import Path
import time
from zoneinfo import ZoneInfo

import discover
import promoter_agendas as promoter


def index_signature(row):
    """Fingerprint only the visible card, not changing catalogue-match hints."""
    fields = [row[k] for k in ("sourceUrl", "title", "date", "venueHint",
                               "cityHint", "sensitiveNotice")]
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def run(catalogue, *, today, registry=None, detail_limit=0, prior_attempts=None,
        prior_signatures=None,
        fetch=discover.download, robots=discover.robots_allow, sleep=time.sleep):
    if type(detail_limit) is not int or not 0 <= detail_limit <= 4:
        raise ValueError("Detail budget must be 0..4")
    cache = {}
    if not robots(promoter.BASE, cache):
        raise ValueError("Producer index not permitted")
    html, final = fetch(promoter.BASE)
    if final != promoter.BASE:
        raise ValueError("Unexpected producer redirect")
    report = promoter.coverage(promoter.read_index(html, today), catalogue, registry)
    # Fresh links only. Old attempt dates control scheduling, not evidence.
    # Unchecked/oldest cards precede the same-day editorial tie-break.
    signatures = {r["sourceUrl"]: index_signature(r) for r in report["rows"]}
    active = set(signatures)
    attempts = {}
    if isinstance(prior_attempts, dict):
        for url, raw in prior_attempts.items():
            if (url not in active or not isinstance(raw, str)
                    or (prior_signatures is not None and
                        prior_signatures.get(url) != signatures[url])):
                continue
            try:
                checked = dt.date.fromisoformat(raw)
                if raw == checked.isoformat() and checked <= today:
                    attempts[url] = raw
            except ValueError:
                continue
    chosen = sorted(report["rows"], key=lambda r: (
        attempts.get(r["sourceUrl"], ""),
        not r["sensitiveNotice"], bool(r["exactCatalogueTitleHints"]),
        " + " not in r["title"], r["date"], r["sourceUrl"]))[:detail_limit]
    details = []
    for row in chosen:
        url = row["sourceUrl"]
        attempts[url] = today.isoformat()
        if not robots(url, cache):
            details.append({"sourceUrl": url, "result": "ROBOTS_HELD"})
            continue
        sleep(2)
        try:
            page, final = fetch(url)
            if final != url:
                raise ValueError("Unexpected detail redirect")
            details.append(promoter.review_detail(page, row))
        except (OSError, ValueError, UnicodeError, RecursionError):
            details.append({"sourceUrl": url, "result": "DETAIL_HELD"})
    return dict(report, schema="grossesondes.concert.promoter-agenda-review.v1",
                source=promoter.BASE, asOf=today.isoformat(), detailReviews=details,
                detailAttempts=attempts, indexSignatures=signatures,
                approvalsProposed=0, publicationAllowed=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalogue", type=Path, required=True)
    parser.add_argument("--registry", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--detail-limit", type=int, default=0)
    args = parser.parse_args()
    catalogue = json.loads(args.catalogue.read_text(encoding="utf-8"))
    registry = json.loads(args.registry.read_text(encoding="utf-8")) if args.registry else None
    report = run(catalogue, today=dt.datetime.now(ZoneInfo("Europe/Paris")).date(),
                 registry=registry, detail_limit=args.detail_limit)
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write("\n")
    print(json.dumps({"totalCards": report["totalCards"], "heldCards": report["heldCards"],
                      "futureRows": len(report["rows"]),
                      "exactTitleVenueDateHints": sum(bool(r["exactCatalogueTitleHints"]) for r in report["rows"]),
                      "headlinerOnlyHints": sum(bool(r["headlinerOnlyHints"]) for r in report["rows"]),
                      "cityConflictHints": sum(bool(r["cityConflictHints"]) for r in report["rows"]),
                      "detailReviews": len(report["detailReviews"]),
                      "publicationAllowed": False}))


if __name__ == "__main__":
    main()
