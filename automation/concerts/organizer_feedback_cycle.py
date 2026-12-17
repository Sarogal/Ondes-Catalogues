"""Daily private review of organizer feedback sources; no admission authority.

This job is called by the existing Concerts intake. One producer index,
at most four rotating detail pages, and one official calendar per local day.
A failed attempt is not evidence, and a previous good snapshot is never
silently relabelled as fresh. No source URL comes from the private state.
"""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import tempfile
from zoneinfo import ZoneInfo

import discover
import promoter_agenda_probe as promoter
import official_ics_probe as calendar
import official_ics_review as ics

SCHEMA = "grossesondes.concert.organizer-feedback-review.v1"
SOURCES = ("producer", "calendar")
MAX_STATE = 2_000_000


def load_state(path):
    if not path.exists():
        return {"schema": SCHEMA, "publicationAllowed": False,
                "approvalsProposed": 0, "sources": {}}
    with path.open("rb") as stream:
        raw = stream.read(MAX_STATE + 1)
    if len(raw) > MAX_STATE:
        raise ValueError("Oversized private review state")
    return json.loads(raw)


def validate(state, today):
    if (not isinstance(state, dict) or state.get("schema") != SCHEMA
            or state.get("publicationAllowed") is not False
            or state.get("approvalsProposed") != 0
            or not isinstance(state.get("sources"), dict)
            or set(state["sources"]) - set(SOURCES)):
        raise ValueError("Invalid private review state")
    for kind, row in state["sources"].items():
        if not isinstance(row, dict):
            raise ValueError("Invalid source state")
        attempt = dt.date.fromisoformat(row["attemptedOn"])
        if attempt > today or row.get("status") not in ("read", "held"):
            raise ValueError("Invalid attempt state")
        snapshot = row.get("snapshot")
        if snapshot is not None:
            expected_schema = (ics.SCHEMA if kind == "calendar"
                               else "grossesondes.concert.promoter-agenda-review.v1")
            expected_url = calendar.FEED if kind == "calendar" else promoter.promoter.BASE
            if (not isinstance(snapshot, dict)
                    or snapshot.get("schema") != expected_schema
                    or snapshot.get("source") != expected_url
                    or snapshot.get("publicationAllowed") is not False
                    or snapshot.get("approvalsProposed") != 0
                    or dt.date.fromisoformat(snapshot["asOf"]) > attempt
                    or (row["status"] == "read" and snapshot["asOf"] != row["attemptedOn"])
                    or not isinstance(snapshot.get("rows"), list)
                    or len(snapshot["rows"]) > 300):
                raise ValueError("Invalid previous snapshot")
    return state


def retain_detail_history(previous, fresh):
    """Keep distinct last attempts and last successful detail reads for active cards.

    A changed card invalidates its old evidence; removal is not cancellation.
    No historical success is presented as a fresh read or used as a URL authority.
    """
    day = fresh["asOf"]
    signatures = fresh["indexSignatures"]
    active = {r["sourceUrl"]: r for r in fresh["rows"]}
    if (set(signatures) != set(active)
            or any(promoter.index_signature(r) != signatures[url]
                   for url, r in active.items())):
        raise ValueError("Invalid producer index signatures")
    old = previous.get("detailHistory", {}) if previous else {}
    if not isinstance(old, dict) or len(old) > 300:
        raise ValueError("Invalid detail history")
    history = {}
    for url, sig in signatures.items():
        prior = old.get(url)
        if isinstance(prior, dict) and prior.get("indexSignature") == sig:
            history[url] = dict(prior)
    for detail in fresh.get("detailReviews", []):
        url = detail["sourceUrl"]
        if url not in active or fresh["detailAttempts"].get(url) != day:
            raise ValueError("Detail read outside current programme")
        entry = dict(history.get(url, {}), indexSignature=signatures[url],
                     lastAttemptOn=day, lastAttemptStatus="held")
        if detail.get("result") in ("DETAIL_HELD", "ROBOTS_HELD"):
            entry["lastAttemptStatus"] = detail["result"].lower()
        elif (detail.get("publicationAllowed") is False
              and detail.get("genreToConfirm") is True
              and isinstance(detail.get("issues"), list)):
            entry.update(lastAttemptStatus="read", lastReadOn=day,
                         lastRead=detail)
        else:
            raise ValueError("Unrecognised detail result")
        history[url] = entry
    fresh = dict(fresh, detailHistory=history)
    fresh["detailCoverage"] = {
        "activeCards": len(active),
        "attemptedCards": len(history),
        "readCards": sum("lastRead" in h for h in history.values()),
        "lastAttemptHeldCards": sum(h["lastAttemptStatus"] != "read"
                                    for h in history.values()),
        "lastReadWithIssues": sum(bool(h.get("lastRead", {}).get("issues"))
                                  for h in history.values()),
    }
    return fresh


def calendar_snapshot(catalogue, today, fetch=discover.download,
                      robots=discover.robots_allow):
    cache = {}
    if not robots(calendar.FEED, cache):
        raise ValueError("Calendar not permitted")
    body, final = fetch(calendar.FEED, cap=ics.MAX_BODY)
    if final != calendar.FEED:
        raise ValueError("Unexpected calendar redirect")
    return calendar.public_matches(ics.review(body, calendar.FEED, today), catalogue)


def cycle(state, catalogue, registry, today, *, producer_read=promoter.run,
          calendar_read=calendar_snapshot):
    if type(today) is not dt.date:
        raise ValueError("Expected local civil date")
    if (catalogue.get("schemaVersion") != 1
            or registry.get("schema") != "grossesondes.concert.intake.v1"
            or not isinstance(registry.get("items"), dict)):
        raise ValueError("Invalid public or private comparison inputs")
    validate(state, today)
    result = dict(state, sources=dict(state["sources"]))
    for kind in SOURCES:
        previous = state["sources"].get(kind, {})
        if previous.get("attemptedOn") == today.isoformat():
            continue
        old = previous.get("snapshot")
        row = dict(previous, attemptedOn=today.isoformat(), status="held")
        try:
            if kind == "producer":
                fresh = producer_read(catalogue, today=today, registry=registry,
                                      detail_limit=4, prior_attempts=(old or {}).get("detailAttempts"),
                                      prior_signatures=(old or {}).get("indexSignatures"))
                fresh = retain_detail_history(old, fresh)
            else:
                fresh = calendar_read(catalogue, today)
                row["changeNotices"] = ics.compare(old, fresh) if old else []
            row.update(status="read", snapshot=fresh)
            validate(dict(result, sources={kind: row}), today)
        except (OSError, ValueError, UnicodeError, KeyError, TypeError, RecursionError):
            # Preserve the last successful snapshot, including its original asOf.
            row = dict(previous, attemptedOn=today.isoformat(), status="held")
        result["sources"][kind] = row
    return validate(result, today)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalogue", type=Path, required=True)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    args = parser.parse_args()
    state = load_state(args.state)
    catalogue = json.loads(args.catalogue.read_text(encoding="utf-8"))
    registry = json.loads(args.registry.read_text(encoding="utf-8"))
    today = dt.datetime.now(ZoneInfo("Europe/Paris")).date()
    result = cycle(state, catalogue, registry, today)
    if result != state:
        content = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        if len(content.encode("utf-8")) > MAX_STATE:
            raise ValueError("Oversized result")
        fd, tmp = tempfile.mkstemp(prefix=".organizer-review-", dir=args.state.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write(content)
            os.replace(tmp, args.state)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    # No private rows, names, URLs or evidence in public logs.
    print("Organizer feedback private review; no publication or approval.")


if __name__ == "__main__":
    main()
