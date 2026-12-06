#!/usr/bin/env python3
"""MusicBrainz name-to-identity discovery: private hypotheses, never proof.

Only the public artist name is queried, never registry IDs, venues or events.
The fixed HTTPS API is rate limited, redirects and proxies disabled. Community
genres and official-homepage relations are navigation hints, not authority.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import time
import unicodedata
import uuid
from collections import Counter
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import (build_opener, HTTPRedirectHandler, ProxyHandler,
                            Request)
from zoneinfo import ZoneInfo

import artist_genre_knowledge as knowledge
import open_world_frontier as frontier

SCHEMA = "grossesondes.concert.musicbrainz-research.v1"
BASE = "https://musicbrainz.org/ws/2/artist/"
AGENT = "GrossesOndes-Concerts/1.0 (https://grosses-ondes.fr/)"
MAX_NAMES = 12
MAX_BYTES = 400_000
SEARCH_LIMIT = 20


class OversizedDirectoryResponse(ValueError):
    """Bounded response exceeded the transport budget, not an identity result."""


class DirectoryServiceError(ValueError):
    """Known service-wide API errors, never remote error text."""
    def __init__(self, kind):
        self.kind = kind if kind in {"maxlag", "ratelimited", "readonly"} else "api_error"
        super().__init__(self.kind)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self):
        self.opener = build_opener(ProxyHandler({}), NoRedirect())
        self.last = None

    def __call__(self, path, params):
        if path and not valid_id(path):
            raise ValueError("Invalid MusicBrainz ID")
        if self.last is not None:
            time.sleep(max(0, 1.1 - (time.monotonic() - self.last)))
        self.last = time.monotonic()
        url = BASE + path + "?" + urlencode(dict(params, fmt="json"))
        req = Request(url, headers={"User-Agent": AGENT,
                                   "Accept": "application/json",
                                   "Accept-Encoding": "identity"})
        with self.opener.open(req, timeout=8) as response:
            raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise OversizedDirectoryResponse("MusicBrainz response too large")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Invalid MusicBrainz object")
        return data


def valid_id(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except (ValueError, TypeError, AttributeError):
        return False


def exact(value):
    return (unicodedata.normalize("NFKC", value).strip().casefold()
            if isinstance(value, str) else "")


# Exact editorial placeholders, not a name pattern or an artist blacklist.
# Explicit performer fields remain eligible even for unconventional names.
FALLBACK_SUPPORT_LABELS = frozenset({
    "1re partie", "1ere partie", "1 er partie", "1 ere partie", "premiere partie",
    "premiere partie surprise", "support act", "opening act",
})


def candidate_tasks(registry, today, *, future_dates=None, genre_blocked_dates=None):
    if (not isinstance(registry, dict)
            or registry.get("schema") != "grossesondes.concert.intake.v1"
            or not isinstance(registry.get("items"), dict)):
        raise ValueError("Invalid private registry")
    names = {}
    for record in registry["items"].values():
        if not isinstance(record, dict) or record.get("status") != "pending_review":
            continue
        lead = record.get("candidate")
        if (not isinstance(lead, dict)
                or lead.get("publicationAllowed") is not False
                or lead.get("reviewRequired") is not True
                or lead.get("cancellationNotice") is True):
            continue
        try:
            day = dt.date.fromisoformat(lead.get("date"))
            if day < today:
                continue
        except (TypeError, ValueError):
            continue
        explicit = lead.get("officialArtistNames")
        named = isinstance(explicit, list) and bool(explicit)
        for name in frontier.observed_artists(lead):
            if (not named and frontier.normalized(name) in FALLBACK_SUPPORT_LABELS
                    or frontier.normalized(name) in {"concert", "concert du dimanche",
                        "concert tot", "open mic", "scene ouverte", "jeudi chanson"}):
                continue
            key = exact(name)
            if future_dates is not None:
                future_dates.setdefault(key, set()).add(day)
            if (genre_blocked_dates is not None
                    and lead.get("reviewBucket") in {"genre_unknown","genre_tag_review"}):
                genre_blocked_dates.setdefault(key, set()).add(day)
            # Prefer an actual named performer, then the nearest show;
            # keep fallback leads eligible, including new or unusual acts.
            task = (0 if named else 1, day.toordinal(), name)
            if key not in names or task < names[key]:
                names[key] = task
    return names


def directory_priority(row, future_dates, genre_blocked_dates=None):
    # Preserve oldest/unvisited first, then named-performer priority.
    # Among equally due names, a verified artist profile may help several
    # distinct future dates. Duplicate observations of one date count once.
    # Scheduling only: no inferred identity, genre or publication authority.
    age, named, day, key, _ = row
    blocked = (genre_blocked_dates or {}).get(key, ())
    # A genre-blocked future date is a more useful research lead than an
    # arbitrary future observation. Age remains primary to avoid starvation.
    return age, named, -len(blocked), -len(future_dates.get(key, ())), day, key


def candidate_names(registry, today):
    return {key: task[2] for key, task in candidate_tasks(registry, today).items()}


def research(name, request):
    # Literal phrase; never let artist text inject Lucene operators.
    phrase = name.replace("\\", "\\\\").replace('"', '\\"')
    search = request("", {"query": 'artist:"' + phrase + '"',
                          "limit": SEARCH_LIMIT})
    rows, count = search.get("artists"), search.get("count")
    if (not isinstance(rows, list) or type(count) is not int
            or count < 0 or count < len(rows)):
        raise ValueError("Malformed artist search")
    if count > len(rows):
        return {"status": "ambiguous_or_incomplete"}
    matches = [x for x in rows if isinstance(x, dict)
               and exact(x.get("name")) == exact(name)]
    if len(matches) != 1:
        return {"status": "ambiguous_or_incomplete" if matches else "not_found"}
    candidate = matches[0]
    mbid = candidate.get("id")
    if not valid_id(mbid):
        raise ValueError("Malformed artist identity")
    detail = request(mbid, {"inc": "url-rels+genres"})
    if (detail.get("id") != mbid or exact(detail.get("name")) != exact(name)
            or detail.get("type") not in {"Group", "Person", "Orchestra", "Choir"}):
        return {"status": "identity_held"}
    genres = knowledge._genre_labels([
        x.get("name") for x in detail.get("genres", [])
        if isinstance(x, dict) and isinstance(x.get("name"), str)
        and type(x.get("count")) is int and x["count"] > 0
    ])
    links = set()
    for row in detail.get("relations", []):
        if (not isinstance(row, dict) or row.get("type") != "official homepage"
                or row.get("target-type") != "url" or row.get("ended") is True):
            continue
        target = row.get("url")
        target = target.get("resource") if isinstance(target, dict) else None
        if not isinstance(target, str) or not target.startswith("https://"):
            continue
        parts = urlsplit(target)
        if not parts.hostname or parts.username or parts.password or parts.fragment:
            continue
        if not parts.path:
            target = parts._replace(path="/").geturl()
        links.add(target)
    return {"status": "hypothesis", "mbid": mbid, "genres": genres,
            "homepageHints": sorted(links), "artistType": detail["type"]}


def service_failure_kind(exc):
    """Bounded diagnostics; never persist exception text, URLs or credentials."""
    if isinstance(exc, DirectoryServiceError):
        return exc.kind
    if isinstance(exc, OversizedDirectoryResponse):
        return "oversized_response"
    if isinstance(exc, HTTPError):
        return "http_" + str(exc.code)
    if isinstance(exc, URLError):
        if isinstance(exc.reason, TimeoutError):
            return "timeout"
        return "url_error"
    if isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, OSError):
        return "network_error"
    return "invalid_response"


def build(registry, today, *, prior=None, limit=MAX_NAMES, request=None):
    if type(limit) is not int or not 1 <= limit <= MAX_NAMES:
        raise ValueError("Invalid MusicBrainz budget")
    if prior is None:
        prior = {"schema": SCHEMA, "publicationAllowed": False, "entries": {}}
    if (not isinstance(prior, dict) or prior.get("schema") != SCHEMA
            or prior.get("publicationAllowed") is not False
            or not isinstance(prior.get("entries"), dict)):
        raise ValueError("Untrusted MusicBrainz memory")
    entries = dict(prior["entries"])
    future_dates, genre_blocked_dates = {}, {}
    names = candidate_tasks(registry, today, future_dates=future_dates,
                            genre_blocked_dates=genre_blocked_dates)
    eligible = []
    for key, (priority, date, name) in names.items():
        entry = entries.get(key, {})
        try:
            age = (today - dt.date.fromisoformat(entry["checkedAt"])).days
        except (TypeError, KeyError, ValueError):
            age = 99999
        if age >= (30 if entry.get("status") == "hypothesis" else 7):
            eligible.append((-age, priority, date, key, name))
    counters = Counter()
    request = request if request is not None else Client()
    checked = 0
    blocked_checked = 0
    ordered = sorted(eligible, key=lambda row: directory_priority(
        row, future_dates, genre_blocked_dates))
    # A failed request must not pin every future cycle to the same artist.
    # Rotate the next cycle after that name without declaring it researched.
    cursor = prior.get("serviceRetryAfterKey")
    if isinstance(cursor, str):
        for i, (_, _, _, key, _) in enumerate(ordered):
            if key == cursor:
                ordered = ordered[i + 1:] + ordered[:i + 1]
                break
    failure = None
    retry_after_key = None
    oversized = 0
    for _, _, _, key, name in ordered[:limit]:
        checked += 1
        blocked_checked += key in genre_blocked_dates
        try:
            result = research(name, request)
        except OversizedDirectoryResponse:
            # One large artist record must not block all following names.
            # Cool down only this identity, without asserting a genre or URL.
            entries[key] = {"status": "response_too_large", "artistName": name,
                            "checkedAt": today.isoformat(), "identityVerified": False,
                            "publicationAllowed": False}
            counters["response_too_large"] += 1
            oversized += 1
            if oversized >= 2:
                # Two bounded failures in one cycle may be systemic.
                failure, retry_after_key = "oversized_response", key
                break
            continue
        except (ValueError, TypeError, OSError, TimeoutError, KeyError) as exc:
            # Stop on service failure or rate limiting; keep prior memory.
            counters["serviceHeld"] += 1
            failure = service_failure_kind(exc)
            retry_after_key = key
            break
        entries[key] = dict(result, artistName=name, checkedAt=today.isoformat(),
                            identityVerified=False, publicationAllowed=False)
        counters[result["status"]] += 1
    return {"schema": SCHEMA, "asOf": today.isoformat(),
            "publicationAllowed": False, "approvalsProposed": 0,
            "eligibleNames": len(names), "dueNames": len(eligible),
            "namesChecked": checked, "reasonCounts": dict(counters),
            "genreBlockedNames": len(genre_blocked_dates),
            "genreBlockedNamesDue": sum(row[3] in genre_blocked_dates for row in eligible),
            "genreBlockedNamesChecked": blocked_checked,
            "entries": entries,
            "serviceFailureKind": failure,
            "serviceRetryAfterKey": retry_after_key}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--registry", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()
    today = dt.datetime.now(ZoneInfo("Europe/Paris")).date()
    result = build(json.loads(args.registry.read_text("utf-8")), today,
                   prior=json.loads(args.out.read_text("utf-8"))
                   if args.out.exists() else None)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2,
                              sort_keys=True) + "\n", "utf-8")
    tmp.replace(args.out)
    print("MusicBrainz private research:", result["namesChecked"],
          "names checked; zero approvals.")


if __name__ == "__main__":
    main()
