"""Read-only rehearsal of the common music orchestrator.

Only fixed committed inputs, aggregate metrics, no reservation or artist API.
The optional signed archive must originate from the fixed official dated
download in the trusted workflow. GnuPG verifies the detached signature
using a temporary keyring before the pinned fingerprint and hash are checked.
"""
import argparse
import datetime as dt
import json
from pathlib import Path
import subprocess
import sys
import time

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import concert_artist_scope_contract as scope
from scripts.musicbrainz_batch_qualification import MAX_BATCH_IDS
from scripts import musicbrainz_artist_dump as dump
from scripts import musicbrainz_match_storage as match
from scripts import musicbrainz_genre_screen_snapshot as snapshot
from scripts import musicbrainz_current_match_hints as hints
from scripts import music_wikidata_common_planner as planner
from scripts import music_wikidata_lane_preflight as preflight
from scripts import music_wikidata_remote_lease as remote
from scripts import musicbrainz_batch_pilot_storage as store
from scripts import music_wikidata_shared_gate_storage as shared
from scripts import music_pilot_memory_bootstrap as memories
from scripts import music_publisher_registry_git as git_store
from scripts import music_international_genre_taxonomy as taxonomy
from scripts import music_wikidata_qualified_handoff as handoff
from scripts import music_targeted_admission_plan as targeted
from scripts import music_logo_backfill as logo_backfill
from scripts import music_booking_roster_schedule as booking
from scripts import music_wacken_ticket_schedule as wacken
from scripts import music_summer_breeze_schedule as summer_breeze
from scripts import music_booking_roster_nominations as nominations
from scripts import music_wacken_roster_nominations as wacken_nominations
from scripts import music_summer_breeze_roster_nominations as summer_nominations
from zoneinfo import ZoneInfo

# Same reviewed dated origin as the existing MusicBrainz pilot workflow.
# Do not silently substitute a new dump or infer its date from file metadata.
ARCHIVE_DATE = dt.date(2026, 11, 28)
ARCHIVE_ORIGIN = "https://ftp.musicbrainz.org/pub/musicbrainz/data/json-dumps/20261128-001001"


def verified_archive(folder, keyring, *, now):
    folder, keyring = Path(folder).resolve(), Path(keyring).resolve()
    scope.require(folder.is_dir() and keyring.is_dir()
                  and dt.timedelta(0) <= store.pilot.scheduler.day_for(now)-ARCHIVE_DATE
                  <= store.pilot.batch.MAX_ARCHIVE_AGE)
    manifest, signature, archive = (folder / n for n in
                                     ("SHA256SUMS", "SHA256SUMS.asc", "artist.tar.xz"))
    for path in (manifest, signature):
        scope.require(path.is_file() and not path.is_symlink()
                      and 0 < path.stat().st_size <= 100000)
    scope.require(archive.is_file() and not archive.is_symlink()
                  and 0 < archive.stat().st_size <= dump.MAX_COMPRESSED)
    result = subprocess.run(
        ["gpg", "--homedir", str(keyring), "--batch", "--no-tty",
         "--no-auto-key-retrieve", "--status-fd", "1",
         "--verify", str(signature), str(manifest)],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        timeout=30, check=False)
    scope.require(result.returncode == 0 and len(result.stdout) <= 100000)
    sha = dump.signed_manifest_digest(manifest.read_text(encoding="utf-8"),
                                      result.stdout.decode("utf-8"))
    scope.require(dump.digest(archive) == sha)
    return sha


def reciprocal_hints(history, discovery, single, *, today, intake=None):
    """Do not automatically merge or revive private single-source bindings."""
    return handoff.current_hints(history, discovery, single, today=today, intake=intake)


def name_action(registry, names, single, reciprocal, *, now, festivals=None, archive=None, booking_names=None, wacken_names=None, summer_breeze_names=None):
    """Select one of two operations within the existing name lease.

    Two-hour slot parity rotates across the nominal lane's six-hour
    preference, unlike hour parity under an every-two-hour cron.
    A nonempty alternative always remains eligible when the other is idle.
    """
    day = dt.datetime.fromtimestamp(now, ZoneInfo("Europe/Paris")).date()
    report = targeted.plan(registry, names, single, reciprocal, festivals, archive, booking_names, wacken_names, summer_breeze_names,
                           today=day, limit=1, route="wikidata_only")
    due = names["dueNames"]
    scope.require(type(due) is int and due >= 0)
    directory_due = bool(due) or nominations.directory_due(nominations.combined_labels(booking_names, wacken_names, summer_breeze_names, nominations.archive_roster.labels(archive)), names, today=day)
    if report["candidates"] and (not directory_due or (now // 7200) % 2 == 1):
        return "targeted"
    return "directory" if directory_due else None


def run(public_repo, public_base, private_repo, private_base, *, now, archive_sha=None):
    """Report hypothetical readiness, even with no verified archive."""
    public, private = Path(public_repo).resolve(), Path(private_repo).resolve()
    audit = preflight.committed_report(public, public_base, private, private_base, now=now)
    state, _ = shared.load(private, private_base)
    batch_state, _ = store.load(private, private_base)
    reciprocal = preflight.publisher.load(public, public_base)
    single, _ = memories.single_load(private, private_base)

    def committed(path):
        raw = match.committed_bytes(private, private_base, path)
        scope.require(raw is not None)
        return git_store.decode(raw)

    discovery = committed(match.SOURCE)
    names = committed(match.NAME_RESEARCH)
    memory = committed(match.GENRE_TARGET)
    history = committed(match.TARGET)
    encyclopedia = committed(match.ENCYCLOPEDIA)
    registry = committed(match.INTAKE_REGISTRY)
    snapshot.validate(memory)
    scope.require(isinstance(encyclopedia, dict)
                  and registry["schema"] == "grossesondes.concert.intake.v1")
    pages = discovery["pages"]
    scope.require(isinstance(pages, dict) and all(type(p["complete"]) is bool for p in pages.values()))
    genres = set(taxonomy.GENRES) | {"Q38848", "Q83270", "Q3071"}
    scope.require(set(pages) <= genres)
    due = names["dueNames"]
    scope.require(type(due) is int and due >= 0)
    # This is previous-cycle name readiness, not a guarantee of work today.
    day = store.pilot.scheduler.day_for(now)
    festivals = targeted.committed_festivals(public, public_base)
    archive = targeted.committed_archive(public, public_base)
    labels = nominations.committed_names(public, public_base, private, private_base,
                                         today=day, archive=archive)
    wacken_labels = wacken_nominations.committed_names(public, public_base, private, private_base,
                                                      today=day, archive=archive)
    summer_labels = summer_nominations.committed_names(public, public_base, private, private_base,
                                                      today=day, archive=archive)
    archive = nominations.archive_roster.attach(public, public_base, private, private_base, archive, today=day)
    pairs, qualified_bootstrap = handoff.choose(
        handoff.combined_hints(history, discovery, single, reciprocal, today=day,
                               intake=registry, names=names, festivals=festivals,
                               archive=archive, booking_names=labels, wacken_names=wacken_labels, summer_breeze_names=summer_labels), batch_state, reciprocal, now=now)
    _, reciprocal_ticket = store.pilot.scheduler.reserve(reciprocal, pairs, now=now)
    expected = memory["report"]["sourceSha256"]
    _, ticket = store.pilot.reserve(batch_state["pilot"], memory, discovery, reciprocal,
                                   single, now=now, expected_sha=expected, intake=registry)
    count = len(ticket["keys"]) if ticket is not None else 0
    scope.require(0 <= count <= MAX_BATCH_IDS)
    authenticated = archive_sha is not None
    scope.require(not authenticated or dump.SHA.fullmatch(archive_sha))
    matches = authenticated and archive_sha == expected
    action = name_action(registry, names, single, reciprocal["admissions"], now=now,
                         festivals=festivals, archive=archive, booking_names=labels, wacken_names=wacken_labels, summer_breeze_names=summer_labels)
    # Previous committed directory metrics are scheduling hints, not proof
    # of present-day readiness. A full normal operation's worth of genre
    # blockers justifies the extra slot only if the directory is selected.
    blocked_due = names.get("genreBlockedNamesDue", 0)
    scope.require(type(blocked_due) is int and 0 <= blocked_due <= due)
    priority_directory = action == "directory" and blocked_due >= 24
    # Keep targeted admissions and the expressly reserved genre-backlog slot.
    # Otherwise one existing name operation per two days may backfill logos.
    logo_due = bool(logo_backfill.select(names, reciprocal["admissions"], today=day, batch=batch_state))
    priority_logo = logo_due and logo_backfill.priority_slot(now)
    if priority_logo or (logo_due and action != "targeted"
                         and not (priority_directory and (now // 7200) % 6 == 0)):
        action = "logo_backfill"
        priority_directory = False
    priority_booking = not priority_logo and booking.due(
        private, private_base, now=now, last_transition=state["lastTransitionAt"])
    if priority_booking:
        action = "booking_roster"
        priority_directory = False
    priority_wacken = not (priority_logo or priority_booking) and wacken.due(
        private, private_base, now=now, last_transition=state["lastTransitionAt"])
    if priority_wacken:
        action = "wacken_ticket"
        priority_directory = False
    priority_summer_breeze = not (priority_logo or priority_booking or priority_wacken) and summer_breeze.due(
        private, private_base, now=now, last_transition=state["lastTransitionAt"])
    if priority_summer_breeze:
        action = "summer_breeze"
        priority_directory = False
    ready = {"discovery": any(g not in pages or not pages[g]["complete"] for g in genres),
             "name_research": action is not None,
             "reciprocal_admission": reciprocal_ticket is not None,
             "batch_qualification": count > 0 and matches}
    decision = planner.plan(audit, state, batch_state["pilot"], reciprocal, ready,
                            now=now, archive_authenticated=matches,
                            qualified_bootstrap=qualified_bootstrap,
                            priority_directory=priority_directory, priority_logo=priority_logo,
                            priority_booking=priority_booking, priority_wacken=priority_wacken,
                            priority_summer_breeze=priority_summer_breeze)
    match.check_checkout(private, private_base)
    preflight.publisher.load(public, public_base)
    scope.require(remote.remote_head(public) == public_base
                  and remote.remote_head(private) == private_base)
    return dict(decision, candidateCount=count,
                archiveAuthenticated=authenticated, archiveMatchesScreening=matches,
                previousNameDueCount=due, nameAction=action, blockers=audit["blockers"],
                reservationWritten=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("public-repo", "private-repo"):
        parser.add_argument("--"+name, required=True, type=Path)
    for name in ("public-base", "private-base"):
        parser.add_argument("--"+name, required=True)
    parser.add_argument("--archive-dir", type=Path)
    parser.add_argument("--keyring", type=Path)
    args = parser.parse_args()
    try:
        scope.require((args.archive_dir is None) == (args.keyring is None))
        sha = None if args.archive_dir is None else verified_archive(
            args.archive_dir, args.keyring, now=int(time.time()))
        report = run(args.public_repo, args.public_base, args.private_repo,
                     args.private_base, now=int(time.time()), archive_sha=sha)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError,
            subprocess.SubprocessError, RecursionError, OverflowError):
        raise SystemExit("Common music rehearsal refused; no state written") from None
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
