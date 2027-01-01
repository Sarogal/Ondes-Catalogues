#!/usr/bin/env python3
"""Independent bounded artist-homepage discovery; never publication evidence.

Only public performer names reach the fixed Wikidata API. Directory identities
and websites are untrusted navigation hints; no community genre is imported.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError
import re
import time
from collections import Counter
from pathlib import Path
import sys
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, ProxyHandler, Request
from zoneinfo import ZoneInfo

import open_world_musicbrainz as mb
import source_admission_intake as intake

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts import music_wikidata_name_review_hints as review_hints
from scripts import music_targeted_review_attempts as review_attempts
from scripts import music_logo_backfill as logo_backfill
from scripts import music_booking_roster_nominations as booking
from scripts import concert_artist_scope_contract as scope
from automation.concerts.festival_music_encyclopedia import archive_observations

SCHEMA = "grossesondes.concert.wikidata-research.v1"
BASE = "https://www.wikidata.org/w/api.php"
MAX_NAMES = 24
MAX_REVIEW_SECONDS = 120  # soft budget between completed name lookups
MAX_BYTES = 600_000
SEARCH_LIMIT = 20
MAX_EXACT_MATCHES = 6
SERVICE_COOLDOWN = 3600
# Only explicit non-performer classes can eliminate an exact-name collision.
# Unknown types, humans without musical claims, and incomplete data stay held.
NON_PERFORMER_TYPES = frozenset({"Q4167410", "Q11424", "Q482994", "Q7366"})


def valid_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r"Q[1-9][0-9]{0,15}", value))


def retry_delay(value, now):
    """Bounded parsing, with no truncation of a valid server delay."""
    if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 12:
        return max(SERVICE_COOLDOWN, int(value))
    if isinstance(value, str) and len(value) <= 128:
        try:
            date = parsedate_to_datetime(value)
            if date.tzinfo is not None:
                return max(SERVICE_COOLDOWN, math.ceil(date.timestamp() - now))
        except (ValueError, TypeError, OverflowError, OSError):
            pass
    return SERVICE_COOLDOWN


def epoch(value):
    if type(value) is not int or not 0 <= value <= 253402300799:
        raise ValueError("Invalid service clock")
    return value


class Client:
    def __init__(self):
        self.opener = build_opener(ProxyHandler({}), mb.NoRedirect())
        self.last = None

    def __call__(self, params):
        if self.last is not None:
            time.sleep(max(0, 1.1 - (time.monotonic() - self.last)))
        self.last = time.monotonic()
        req = Request(BASE + "?" + urlencode(dict(params, format="json", maxlag=5)),
                      headers={"User-Agent": mb.AGENT, "Accept": "application/json",
                               "Accept-Encoding": "identity"})
        with self.opener.open(req, timeout=8) as response:
            raw = response.read(MAX_BYTES + 1)
            retry_header = response.headers.get("Retry-After")
        if len(raw) > MAX_BYTES:
            raise mb.OversizedDirectoryResponse("Oversized directory response")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Directory unavailable")
        if "error" in data:
            error = data["error"]
            code = error.get("code") if isinstance(error, dict) else None
            exc = mb.DirectoryServiceError(code if isinstance(code, str) else None)
            exc.retry_header = retry_header
            raise exc
        return data


def claims(entity, prop):
    rows = entity.get("claims", {}).get(prop, [])
    if not isinstance(rows, list) or len(rows) > 100:
        return []
    values = []
    for row in rows:
        if not isinstance(row, dict) or row.get("rank") == "deprecated":
            continue
        snak = row.get("mainsnak") or {}
        value = (snak.get("datavalue") or {}).get("value")
        if snak.get("snaktype") == "value":
            values.append(value)
    return values


def ids(entity, prop):
    return {v["id"] for v in claims(entity, prop)
            if isinstance(v, dict) and valid_id(v.get("id"))}


def research(name, request):
    # Search both languages; do not pick the top hit or silently resolve
    # homonyms. A continued result set is incomplete, not a unique identity.
    matches = set()
    for lang in ("fr", "en"):
        data = request({"action": "wbsearchentities", "search": name,
                        "language": lang, "type": "item", "limit": SEARCH_LIMIT})
        if "search-continue" in data or "continue" in data:
            return {"status": "ambiguous_or_incomplete"}
        rows = data.get("search")
        if not isinstance(rows, list) or len(rows) >= SEARCH_LIMIT:
            return {"status": "ambiguous_or_incomplete"}
        for row in rows:
            if not isinstance(row, dict):
                continue
            match = row.get("match") or {}
            if mb.exact(row.get("label")) == mb.exact(name) or (
                    isinstance(match, dict) and mb.exact(match.get("text")) == mb.exact(name)):
                if not valid_id(row.get("id")):
                    raise ValueError("Malformed identity")
                matches.add(row["id"])
    if not matches:
        return {"status": "not_found"}
    if len(matches) > MAX_EXACT_MATCHES:
        return {"status": "ambiguous_or_incomplete"}
    data = request({"action": "wbgetentities", "ids": "|".join(sorted(matches)),
                    "props": "labels|aliases|claims", "languages": "fr|en"})
    entities = data.get("entities")
    if not isinstance(entities, dict):
        return {"status": "identity_held"}
    musicians = []
    unresolved = False
    for qid in sorted(matches):
        entity = entities.get(qid)
        if not isinstance(entity, dict) or entity.get("id") != qid:
            unresolved = True
            continue
        labels = [v.get("value") for v in entity.get("labels", {}).values()
                  if isinstance(v, dict)]
        for rows in entity.get("aliases", {}).values():
            if isinstance(rows, list):
                labels.extend(v.get("value") for v in rows if isinstance(v, dict))
        if mb.exact(name) not in {mb.exact(v) for v in labels}:
            unresolved = True
            continue
        kinds = ids(entity, "P31")
        musical = ("Q215380" in kinds or ("Q5" in kinds and
                   (ids(entity, "P106") & {"Q639669", "Q177220", "Q488205", "Q753110"}
                    or ids(entity, "P136"))))
        if musical:
            musicians.append((qid, entity))
        elif not kinds or not kinds <= NON_PERFORMER_TYPES:
            # A sparse or unfamiliar taxonomy is NOT negative evidence.
            unresolved = True
    if len(musicians) != 1 or unresolved:
        return {"status": "ambiguous_or_incomplete" if len(matches) > 1 else "identity_held"}
    qid, entity = musicians[0]
    # This is still just an unverified navigation hint; no artist identity
    # or event genre is authenticated by filtering directory homonyms.
    links = set()
    for value in claims(entity, "P856"):
        if not isinstance(value, str) or len(value) > 1000:
            continue
        if "\r" in value or "\n" in value or not intake.valid_https(value):
            continue
        parsed = urlsplit(value)
        links.add(parsed._replace(path=parsed.path or "/").geturl())
    return {"status": "hypothesis", "qid": qid, "homepageHints": sorted(links),
            "directoryReviewHints": review_hints.project(entity, qid=qid, name=name)}


def festival_tasks(catalogue, today, concert_names):
    """Public signed lineup names only, never synthetic Concerts records."""
    scope.require(type(today) is dt.date and isinstance(catalogue, dict)
                  and catalogue.get("schema") == 1
                  and isinstance(catalogue.get("festivals"), list)
                  and len(catalogue["festivals"]) <= 5000)
    tasks, variants = {}, {}
    for key in concert_names:
        folded = scope.folded(key)
        if folded:
            variants.setdefault(folded, set()).add(key)
    placeholders = {"tba", "tbc", "special guest", "very special guest",
                    "a venir", "à venir", "surprise", "artistes a venir",
                    "premiere partie", "support act", "opening act"}
    seen = set()
    for row in catalogue["festivals"]:
        scope.require(isinstance(row, dict) and isinstance(row.get("slug"), str)
                      and row["slug"] not in seen)
        seen.add(row["slug"])
        if row.get("status") not in ("Confirmé", "Annoncé"):
            continue
        try:
            start, end = (dt.date.fromisoformat(row[k]) for k in ("startDate", "endDate"))
        except (ValueError, KeyError, TypeError):
            continue
        if start > end or end < today:
            continue
        lineup = row.get("lineup")
        if lineup is None:
            continue
        scope.require(isinstance(lineup, list) and len(lineup) <= 1000)
        for name in lineup:
            exact = scope.exact(name)
            folded = scope.folded(name)
            if not exact or not folded or exact in placeholders or folded in placeholders:
                continue
            key = mb.exact(name)
            variants.setdefault(folded, set()).add(key)
            task = (2, max(start, today).toordinal(), name)
            if key not in concert_names and (key not in tasks or task < tasks[key]):
                tasks[key] = task
    return {key: task for key, task in tasks.items()
            if len(variants[scope.folded(task[2])]) == 1}


def historical_tasks(archive, today, existing_names):
    """Nominate historical names; most recently documented edition breaks ties."""
    tasks, variants = {}, {}
    for key, task in existing_names.items():
        folded = scope.folded(task[2])
        if folded:
            variants.setdefault(folded, set()).add(key)
    for name, row in archive_observations(archive, today):
        key, folded = mb.exact(name), scope.folded(name)
        if not key or not folded:
            continue
        variants.setdefault(folded, set()).add(key)
        task = (3, -dt.date.fromisoformat(row["endDate"]).toordinal(), name)
        if key not in existing_names and (key not in tasks or task < tasks[key]):
            tasks[key] = task
    return {key: task for key, task in tasks.items()
            if len(variants[scope.folded(task[2])]) == 1}


def build(registry, today, *, prior=None, limit=MAX_NAMES, request=None,
          max_seconds=MAX_REVIEW_SECONDS, clock=None, festivals=None, archive=None, booking_names=None, wacken_names=None, summer_breeze_names=None):
    if (type(limit) is not int or not 1 <= limit <= MAX_NAMES
            or type(max_seconds) is not int or not 1 <= max_seconds <= MAX_REVIEW_SECONDS):
        raise ValueError("Invalid directory budget")
    if prior is None:
        prior = {"schema": SCHEMA, "publicationAllowed": False,
                 "approvalsProposed": 0, "entries": {}}
    if (not isinstance(prior, dict) or prior.get("schema") != SCHEMA
            or prior.get("publicationAllowed") is not False
            or prior.get("approvalsProposed") != 0
            or not isinstance(prior.get("entries"), dict)):
        raise ValueError("Invalid directory memory")
    clock = clock if clock is not None else lambda: math.ceil(time.time())
    started_at = epoch(clock())
    prior_failure = prior.get("serviceFailureKind")
    prior_cursor = prior.get("serviceRetryAfterKey")
    if (prior_failure is None) != (prior_cursor is None):
        raise ValueError("Invalid service hold")
    if prior_failure is not None and (not isinstance(prior_failure, str) or not prior_failure
                                      or not isinstance(prior_cursor, str) or not prior_cursor):
        raise ValueError("Invalid service hold")
    if "serviceNotBefore" in prior:
        until = epoch(prior["serviceNotBefore"])
        observed = epoch(prior.get("serviceHoldObservedAt"))
        if observed > started_at or until < observed or (prior_failure is None and (until or observed)):
            raise ValueError("Invalid service hold chronology")
        if prior_failure is not None and until < observed + SERVICE_COOLDOWN:
            raise ValueError("Invalid service hold duration")
    elif prior_failure is not None:
        # Legacy failure has no trusted expiry. Persist a conservative hold
        # on first observation and do not make a network request this cycle.
        observed, until = started_at, epoch(started_at+SERVICE_COOLDOWN)
    else:
        observed = until = 0
    held = started_at < until
    entries = dict(prior["entries"])
    targeted = review_attempts.read(prior, today=today)
    future_dates, genre_blocked_dates = {}, {}
    names = mb.candidate_tasks(registry, today, future_dates=future_dates,
                               genre_blocked_dates=genre_blocked_dates)
    festival_names = festival_tasks(festivals, today, names) if festivals is not None else {}
    names.update(festival_names)
    historical_names = historical_tasks(archive, today, names) if archive is not None else {}
    names.update(historical_names)
    booking_tasks = booking.directory_tasks(booking.combined_labels(booking_names, wacken_names, summer_breeze_names, booking.archive_roster.labels(archive)),
                                             names, exact=mb.exact)
    names.update(booking_tasks)
    due = []
    migration_keys = set()
    for key, (priority, day, name) in names.items():
        entry = entries.get(key, {})
        try:
            age = (today - dt.date.fromisoformat(entry["checkedAt"])).days
        except (KeyError, TypeError, ValueError):
            age = 99999
        # One bounded migration for genre-blocked legacy hypotheses. A null
        # projection means already examined; keep the usual 30-day cadence.
        hypothesis = entry.get("status") == "hypothesis"
        legacy_blocked = hypothesis and key in genre_blocked_dates and "directoryReviewHints" not in entry
        attempt = targeted.get(entry.get("qid"))
        needs_refresh = (hypothesis and attempt is not None
                         and review_attempts.day(attempt["retryOn"]) <= today
                         and entry.get("checkedAt", "") <= attempt["attemptedOn"])
        # Migrate old hypotheses once, even if recently reviewed before the
        # projection existed. Do not retry future-dated or malformed entries.
        legacy_festival = (hypothesis and (key in festival_names or key in historical_names or key in booking_tasks)
                           and "directoryReviewHints" not in entry)
        migration_due = (legacy_blocked or legacy_festival) and 0 <= age < 99999
        if legacy_blocked and migration_due:
            migration_keys.add(key)
        if needs_refresh or migration_due or age >= (30 if hypothesis else 7):
            due.append((-age, priority, day, key, name))
    ordered = sorted(due, key=lambda row: mb.directory_priority(
        row, future_dates, genre_blocked_dates))
    # Reserve at most a quarter of the existing budget for migration,
    # leaving the regular oldest-first research queue eligible. No extra
    # network requests or shortened shared service cooldown.
    migration = sorted((row for row in ordered if row[3] in migration_keys),
                       key=lambda row: (-len(genre_blocked_dates[row[3]]),
                                        row[2], row[0], row[3]))
    priority_rows = migration[:max(1, limit // 4)]
    priority_keys = {row[3] for row in priority_rows}
    ordered = priority_rows + [row for row in ordered if row[3] not in priority_keys]
    cursor = prior.get("serviceRetryAfterKey")
    for i, row in enumerate(ordered):
        if row[3] == cursor:
            ordered = ordered[i + 1:] + ordered[:i + 1]
            break
    ordered, booking_due = booking.split_queue(ordered, booking_tasks)
    if festival_names or historical_names:
        # Historical and upcoming festivals share the existing quarter.
        # When both queues are populated, reserve one third for history.
        # Unused festival slots may serve the other festival queue.
        festival_budget = limit // 4
        future_due = [row for row in ordered if row[3] in festival_names]
        historical_due = [row for row in ordered if row[3] in historical_names]
        concert_due = [row for row in ordered if row[3] not in festival_names
                       and row[3] not in historical_names]
        historical_budget = min(len(historical_due), festival_budget // 3)
        future_selected = future_due[:festival_budget-historical_budget]
        historical_selected = historical_due[:festival_budget-len(future_selected)]
        # Alternate within the bounded festival share to prevent deferral by
        # the soft time limit from always penalizing historical names.
        chosen = []
        for i in range(max(len(future_selected), len(historical_selected))):
            chosen.extend(future_selected[i:i+1])
            chosen.extend(historical_selected[i:i+1])
        ordered = concert_due[:1] + chosen + concert_due[1:]
    ordered = booking.insert_queue(ordered, booking_due, limit=limit)
    counters, checked, failure, retry = Counter(), 0, None, None
    if not held and ordered:
        request = request if request is not None else Client()
    oversized = 0
    blocked_checked = 0
    deferred = 0
    started = time.monotonic()
    for _, _, _, key, name in (ordered[:limit] if not held else []):
        if time.monotonic() - started >= max_seconds:
            deferred = min(len(ordered), limit) - checked
            break
        checked += 1
        blocked_checked += key in genre_blocked_dates
        try:
            result = research(name, request)
        except mb.OversizedDirectoryResponse:
            entries[key] = {"status": "response_too_large", "artistName": name,
                            "checkedAt": today.isoformat(), "identityVerified": False,
                            "publicationAllowed": False}
            counters["response_too_large"] += 1
            oversized += 1
            if oversized >= 2:
                failure, retry = "oversized_response", key
                observed = max(started_at, epoch(clock()))
                until = epoch(observed + SERVICE_COOLDOWN)
                break
            continue
        except (ValueError, TypeError, AttributeError, KeyError, OSError, TimeoutError) as exc:
            counters["serviceHeld"] += 1
            failure, retry = mb.service_failure_kind(exc), key
            observed = max(started_at, epoch(clock()))
            header = exc.headers.get("Retry-After") if isinstance(exc, HTTPError) and exc.headers else getattr(exc, "retry_header", None)
            until = epoch(observed + retry_delay(header, observed))
            break
        entries[key] = dict(result, artistName=name, checkedAt=today.isoformat(),
                            identityVerified=False, publicationAllowed=False)
        counters[result["status"]] += 1
    if checked == 0:
        failure, retry = prior_failure, prior_cursor
    elif failure is None:
        observed = until = 0
    return {**({review_attempts.FIELD: targeted} if review_attempts.FIELD in prior else {}),
            **({logo_backfill.FIELD: logo_backfill.read(prior)} if logo_backfill.FIELD in prior else {}),
            "schema": SCHEMA, "asOf": today.isoformat(),
            "publicationAllowed": False, "approvalsProposed": 0,
            "eligibleNames": len(names), "dueNames": len(due),
            "namesChecked": checked, "reasonCounts": dict(counters),
            "genreBlockedNames": len(genre_blocked_dates),
            "genreBlockedNamesDue": sum(row[3] in genre_blocked_dates for row in due),
            "genreBlockedNamesChecked": blocked_checked,
            "reviewBudget": limit, "reviewTimeBudgetSeconds": max_seconds,
            "reviewDeferredByTimeBudget": deferred,
            "reviewElapsedSeconds": round(time.monotonic() - started, 2),
            "entries": entries, "serviceFailureKind": failure,
            "serviceRetryAfterKey": retry, "serviceNotBefore": until,
            "serviceHoldObservedAt": observed}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--registry", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--festivals", type=Path)
    p.add_argument("--archive", type=Path)
    p.add_argument("--booking-names", type=Path)
    p.add_argument("--wacken-names", type=Path)
    p.add_argument("--summer-breeze-names", type=Path)
    args = p.parse_args()
    today = dt.datetime.now(ZoneInfo("Europe/Paris")).date()
    result = build(json.loads(args.registry.read_text("utf-8")), today,
                   prior=json.loads(args.out.read_text("utf-8"))
                   if args.out.exists() else None,
                   festivals=json.loads(args.festivals.read_text("utf-8")) if args.festivals else None,
                   archive=json.loads(args.archive.read_text("utf-8")) if args.archive else None,
                   booking_names=json.loads(args.booking_names.read_text("utf-8"))
                   if args.booking_names else None,
                   wacken_names=json.loads(args.wacken_names.read_text("utf-8"))
                   if args.wacken_names else None,
                   summer_breeze_names=json.loads(args.summer_breeze_names.read_text("utf-8"))
                   if args.summer_breeze_names else None)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2,
                              sort_keys=True) + "\n", "utf-8")
    tmp.replace(args.out)
    print("Wikidata private research:", result["namesChecked"], "names checked; zero approvals.")


if __name__ == "__main__":
    main()
