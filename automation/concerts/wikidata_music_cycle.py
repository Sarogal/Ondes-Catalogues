#!/usr/bin/env python3
"""One bounded private music research cycle, with atomic checkpoint + research.

The caller supplies the existing page collector and cross-catalogue builder.
No public output, event approval, source admission or artist authentication.
Run only from a serialized trusted private workflow. A single atomic state
document makes it impossible to advance a cursor without ingesting its page.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

SCHEMA = "grossesondes.music.wikidata-cycle.v1"
PAGE_SCHEMA = "grossesondes.music.wikidata-page.v1"
RESEARCH_SCHEMA = "grossesondes.music.festival-wikidata-research.v1"
from wikidata_music_pages import GENRES as PAGE_GENRES

# Append-only order: old nextGenreIndex and page checkpoints retain meaning.
GENRES = tuple(PAGE_GENRES)
MIN_INTERVAL = dt.timedelta(hours=1)
FAILURE_INTERVAL = dt.timedelta(hours=2)
MAX_PAGE_ARTISTS = 100
MAX_STATE_BYTES = 48_000_000


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("Invalid checkpoint timestamp")
    parsed = dt.datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Naive checkpoint timestamp")
    return parsed.astimezone(dt.timezone.utc)


def require_private(value, schema):
    if (not isinstance(value, dict) or value.get("schema") != schema
            or value.get("publicationAllowed") is not False
            or type(value.get("approvalsProposed")) is not int
            or value["approvalsProposed"] != 0):
        raise ValueError("Invalid private research contract")
    return value


def new_state():
    return {"schema": SCHEMA, "publicationAllowed": False, "approvalsProposed": 0,
            "research": None, "pages": {}, "nextGenreIndex": 0,
            "notBefore": None, "successfulPages": 0, "lastAttempt": None,
            "lastOutcome": "not_started"}


def validate_state(state):
    require_private(state, SCHEMA)
    pages = state.get("pages")
    if not isinstance(pages, dict) or not set(pages) <= set(GENRES):
        raise ValueError("Invalid page checkpoints")
    for genre, page in pages.items():
        require_private(page, PAGE_SCHEMA)
        if page.get("genreQid") != genre or type(page.get("complete")) is not bool:
            raise ValueError("Invalid genre checkpoint")
    research = state.get("research")
    if research is None:
        if pages:
            raise ValueError("Page checkpoint without ingested research")
    else:
        require_private(research, RESEARCH_SCHEMA)
    index, count = state.get("nextGenreIndex"), state.get("successfulPages")
    if (type(index) is not int or not 0 <= index < len(GENRES)
            or type(count) is not int or count < len(pages)):
        raise ValueError("Invalid cycle counters")
    if state.get("notBefore") is not None:
        timestamp(state["notBefore"])
    if state.get("lastAttempt") is not None:
        timestamp(state["lastAttempt"])
    return state


def step(encyclopedia, festivals, now, *, prior, build, collect, held_error, page_error,
         limit=MAX_PAGE_ARTISTS, clock=None, allow_network=True):
    """Refresh local research; collect at most one page if globally eligible.

    Exceptions in ingestion propagate, so callers preserve their old state.
    Service holds are durable across genres; they must never rotate around a
    rate limit. Successful collection also incurs a minimum inter-page delay.
    """
    if not isinstance(now, dt.datetime) or now.tzinfo is None:
        raise ValueError("An offset-aware clock is required")
    if type(allow_network) is not bool:
        raise ValueError("Invalid network permission")
    if type(limit) is not int or not 1 <= limit <= MAX_PAGE_ARTISTS:
        raise ValueError("Invalid entity budget")
    now = now.astimezone(dt.timezone.utc)
    today = now.astimezone(ZoneInfo("Europe/Paris")).date()
    state = validate_state(prior if prior is not None else new_state())
    output = dict(state, pages=dict(state["pages"]))
    research = require_private(build(encyclopedia, festivals, today, prior=state["research"]),
                               RESEARCH_SCHEMA)
    if state["research"] is not None:
        old_candidates = state["research"].get("wikidataCandidates")
        refreshed_candidates = research.get("wikidataCandidates")
        if (not isinstance(old_candidates, dict) or not isinstance(refreshed_candidates, dict)
                or not set(old_candidates) <= set(refreshed_candidates)):
            raise ValueError("Local refresh would discard Wikidata candidates")
    output["research"] = research
    if not allow_network:
        output["lastOutcome"] = "offline_seed_refreshed"
        return validate_state(output)
    output["lastOutcome"] = "cooldown"
    if state["notBefore"] is not None and now < timestamp(state["notBefore"]):
        return output

    choice = None
    for offset in range(len(GENRES)):
        index = (state["nextGenreIndex"] + offset) % len(GENRES)
        genre = GENRES[index]
        previous = state["pages"].get(genre)
        if previous is None or previous["complete"] is False:
            choice = (index, genre, previous)
            break
    if choice is None:
        output["lastOutcome"] = "initial_genre_scan_complete"
        return output

    index, genre, previous = choice
    output["lastAttempt"] = now.isoformat()
    def finished():
        # A Retry-After delay starts when the server response arrives, not
        # when the request starts. The CLI supplies the actual UTC clock.
        current = clock() if clock is not None else now
        if not isinstance(current, dt.datetime) or current.tzinfo is None:
            raise ValueError("Invalid completion clock")
        return max(now, current.astimezone(dt.timezone.utc))
    # Timeouts and service-specific errors must not advance the old cursor.
    try:
        page = collect(genre, today, previous=previous, limit=limit)
    except held_error as exc:
        delay = getattr(exc, "retry_after", None)
        delay = delay if type(delay) is int and delay >= 0 else 3600
        # A gigantic server delay must fail closed rather than overflow.
        try:
            until = finished() + max(MIN_INTERVAL, dt.timedelta(seconds=delay))
        except OverflowError:
            until = dt.datetime.max.replace(tzinfo=dt.timezone.utc)
        output["notBefore"] = until.isoformat()
        output["lastOutcome"] = "service_held"
        return output
    except page_error:
        output["notBefore"] = (finished() + FAILURE_INTERVAL).isoformat()
        output["lastOutcome"] = "invalid_page_held"
        return output
    require_private(page, PAGE_SCHEMA)
    if (page.get("genreQid") != genre or type(page.get("complete")) is not bool
            or page.get("previousCursor") != (previous["nextCursor"] if previous else "")
            or type(page.get("artistCount")) is not int
            or not 0 <= page["artistCount"] <= limit
            or not isinstance(page.get("results"), dict)
            or not isinstance(page["results"].get("bindings"), list)):
        raise ValueError("Unexpected page contract")
    # Only the builder can incorporate a validated page. If it raises, no
    # state is returned and no checkpoint is written by the CLI.
    ingested = require_private(build(encyclopedia, festivals, today,
                                     prior=research, wikidata=page), RESEARCH_SCHEMA)
    old_candidates = research.get("wikidataCandidates")
    new_candidates = ingested.get("wikidataCandidates")
    if (not isinstance(old_candidates, dict) or not isinstance(new_candidates, dict)
            or not set(old_candidates) <= set(new_candidates)):
        raise ValueError("Ingestion would discard earlier Wikidata candidates")
    # Verify all distinct page QIDs were actually incorporated before advancing.
    expected = set()
    for row in page["results"]["bindings"]:
        if not isinstance(row, dict) or not isinstance(row.get("item"), dict):
            raise ValueError("Unexpected page row")
        uri = row["item"].get("value")
        prefix = "http://www.wikidata.org/entity/"
        if not isinstance(uri, str) or not uri.startswith(prefix):
            raise ValueError("Unexpected page entity")
        expected.add(uri[len(prefix):])
    if len(expected) != page["artistCount"] or not expected <= set(new_candidates):
        raise ValueError("Page ingestion incomplete")
    output["research"] = ingested
    output["pages"][genre] = page
    output["successfulPages"] += 1
    output["nextGenreIndex"] = (index + 1) % len(GENRES)
    output["notBefore"] = (finished() + MIN_INTERVAL).isoformat()
    output["lastOutcome"] = "page_ingested"
    return validate_state(output)


def read_json(path):
    if path.stat().st_size > MAX_STATE_BYTES:
        raise ValueError("Research document exceeds size budget")
    return json.loads(path.read_text(encoding="utf-8"))


def write_state(path, state):
    validate_state(state)
    data = (json.dumps(state, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
    if len(data) > MAX_STATE_BYTES:
        raise ValueError("Research state exceeds size budget")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("wb", dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def committed_seed_archive(repo):
    """Read the same committed archive as the targeted qualification lanes.

    The trusted intake workflow supplies its checkout of public main.
    No publication authority is conferred and no working-tree JSON is read.
    """
    from scripts import music_publisher_registry_git as storage
    from scripts.music_targeted_admission_plan import committed_archive
    base = storage.git(repo, "rev-parse", "--verify", "HEAD").decode("ascii").strip()
    archive = committed_archive(repo, base)
    if not isinstance(archive, dict) or archive.get("schema") != 2:
        raise ValueError("Missing committed seed archive")
    if "manualEditorialProfiles" in archive:
        raise ValueError("Manual profiles must come from their dedicated committed blob")
    oid = storage.blob_at(repo, base, storage.MANUAL_EDITORIAL_PROFILES_PATH)
    if oid is not None:
        archive = dict(archive, manualEditorialProfiles=storage.read_blob(repo, oid))
    if "festivalArtistEvidence" in archive:
        raise ValueError("Festival artist evidence must come from its dedicated committed blob")
    oid = storage.blob_at(repo, base, storage.FESTIVAL_ARTIST_EVIDENCE_PATH)
    if oid is not None:
        archive = dict(archive, festivalArtistEvidence=storage.read_blob(repo, oid))
    return archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--encyclopedia", required=True, type=Path)
    parser.add_argument("--festivals", required=True, type=Path)
    archive_source = parser.add_mutually_exclusive_group()
    archive_source.add_argument("--archive", type=Path)
    archive_source.add_argument("--committed-archive-repo", type=Path,
                                help="Use all reviewed archives from the checkout HEAD")
    parser.add_argument("--festival-watch", type=Path)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=MAX_PAGE_ARTISTS)
    parser.add_argument("--offline", action="store_true", help="Refresh local seeds only; no network request")
    args = parser.parse_args()
    # Dependencies are deliberately imported at runtime. The production
    # workflow must only call this after the separately qualified PRs land.
    import festival_music_encyclopedia as seed
    import wikidata_music_pages as wd
    try:
        previous = read_json(args.state) if args.state.exists() else None
        archive = (committed_seed_archive(args.committed_archive_repo)
                   if args.committed_archive_repo else
                   read_json(args.archive) if args.archive else None)
        def build(*values, **kwargs):
            return seed.build(*values, archive=archive, **kwargs)
        result = step(read_json(args.encyclopedia), read_json(args.festivals),
                      dt.datetime.now(dt.timezone.utc), prior=previous, build=build,
                      collect=wd.make_page, held_error=wd.ServiceHeld,
                      page_error=wd.PageError, limit=args.limit,
                      clock=lambda: dt.datetime.now(dt.timezone.utc),
                      allow_network=not args.offline)
        if args.festival_watch and args.festival_watch.is_file():
            from automation.concerts.festival_live_artists import attach
            attach(result["research"], read_json(args.festivals), read_json(args.festival_watch),
                   dt.datetime.now(ZoneInfo("Europe/Paris")).date())
        write_state(args.state, result)
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        print("Private music cycle held; previous checkpoint preserved.")
        return 1
    print("Private music cycle:", result["lastOutcome"], "zero approvals.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
