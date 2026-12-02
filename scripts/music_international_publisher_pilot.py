"""Manual, bounded Publisher pilot for one international artist pair.

Reserve and commit before any directory request. Complete only in the same
serialized job, from the exact committed reservation. A crashed reservation
must be abandoned after its cooldown; it is never replayed automatically.
Neither historical state nor event catalogues are changed.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as git_store
from scripts import music_publisher_registry_bootstrap as bootstrap
from scripts import music_international_admission_scheduler as scheduler
from scripts import music_international_directory_intake as intake
from scripts import musicbrainz_current_match_hints as matches
from scripts.concerts_cloud_sync import generic_publisher_genre_attested

STATE_PATH = "automation/music/international-admissions.json"


def load(repo, base):
    git_store.pinned_main(repo, base)
    bootstrap.require_clean(repo)
    row = git_store.git(repo, "ls-tree", "-z", base, "--", STATE_PATH)
    if not row:
        # Deleted state is not a new installation.
        scope.require(not git_store.git(repo, "log", "--first-parent", "-1",
                                      "--format=%H", base, "--", STATE_PATH).strip())
        return scheduler.empty()
    scope.require(row.endswith(b"\x00") and row.count(b"\x00") == 1)
    meta, name = row[:-1].split(b"\t", 1)
    mode, kind, oid = meta.decode("ascii").split()
    scope.require(mode == "100644" and kind == "blob" and name.decode() == STATE_PATH)
    state = git_store.read_blob(repo, oid)
    scheduler.validate(state)
    return state


def write(repo, base, state):
    scheduler.validate(state)
    git_store.pinned_main(repo, base)
    bootstrap.require_clean(repo)
    target = Path(repo).resolve() / STATE_PATH
    for directory in (target.parent.parent, target.parent):
        scope.require(not directory.is_symlink())
        if directory.exists():
            scope.require(directory.is_dir())
    scope.require(not target.is_symlink() and (not target.exists() or target.is_file()))
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("wb", dir=target.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(git_store.encode(state))
            handle.flush()
            os.fsync(handle.fileno())
            os.chmod(temp, 0o644)
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)


def reserve_hints(repo, base, hints, *, now):
    state = load(repo, base)
    if state["reservation"] is not None:
        # A previous interrupted job never authorizes fresh I/O. Only recover
        # expired reservations and persist the service hold, then stop.
        old = state["reservation"]["key"]
        if now >= state["attempts"][old]["retryAt"]:
            write(repo, base, scheduler.abandon(state, now=now))
            return {"status": "recovered", "reserved": False}
        return {"status": "previous_reservation_held", "reserved": False}
    updated, ticket = scheduler.reserve(state, hints, now=now)
    if ticket is None:
        return {"status": "not_due_or_already_known", "reserved": False}
    qid, mbid = scheduler.split_key(ticket["key"])
    write(repo, base, updated)
    return {"status": "reserved", "reserved": True, "reservedAt": ticket["reservedAt"],
            "wikidataId": qid, "musicbrainzId": mbid}


def reserve(repo, base, qid, mbid, *, now):
    scheduler.pair_key(qid, mbid)
    return reserve_hints(repo, base, [{"wikidataId": qid, "musicbrainzId": mbid}], now=now)


def finish(repo, base, qid, mbid, *, reserved_at, now, transport=None):
    state = load(repo, base)
    ticket = {"key": scheduler.pair_key(qid, mbid), "reservedAt": reserved_at}
    scope.require(state["reservation"] == ticket
                  and reserved_at <= now < reserved_at + scheduler.SERVICE_COOLDOWN)
    # The orchestrator must already have pushed the exact base containing the
    # reservation and must hold the shared publication lock during network I/O.
    updated = scheduler.complete(state, ticket, now=now,
                                 genre_attested=generic_publisher_genre_attested,
                                 transport=transport)
    write(repo, base, updated)
    attempt = updated["attempts"][ticket["key"]]
    report = {"status": attempt["status"],
              "admittedArtists": len(updated["admissions"]["artists"]),
              "nextAllowedAt": updated["nextAllowedAt"],
              "eventPublicationAllowed": False}
    if "diagnostic" in attempt:
        report["heldSource"] = attempt["diagnostic"]["source"]
        report["heldReason"] = attempt["diagnostic"]["reason"]
    return report


def reserve_directory(repo, base, *, now, scheduled=False, read_index=None):
    state = load(repo, base)
    scope.require(type(scheduled) is bool)
    # A scheduled run is deliberately disabled in the absence of an accepted
    # international artist. The explicit variable is a second workflow gate.
    if scheduled and not state["admissions"]["artists"]:
        return {"status": "pilot_not_qualified", "reserved": False}
    if (state["reservation"] is not None
            or now < state["nextAllowedAt"]
            or (state["day"] == scheduler.day_for(now).isoformat()
                and state["dailyAttempts"] >= scheduler.DAILY_LIMIT)):
        return reserve_hints(repo, base, [], now=now)
    reader = read_index if read_index is not None else intake.read_private_index
    index = reader(os.environ.get("GROSSES_ONDES_INTAKE_READ_TOKEN", ""))
    return reserve_hints(repo, base, intake.hints(index, today=scheduler.day_for(now)),
                         now=now)


def reserve_matches(repo, base, *, now, read_snapshot=None):
    """Manual-only source of hints; never bypass the existing service hold."""
    state = load(repo, base)
    if (state["reservation"] is not None
            or now < state["nextAllowedAt"]
            or (state["day"] == scheduler.day_for(now).isoformat()
                and state["dailyAttempts"] >= scheduler.DAILY_LIMIT)):
        return reserve_hints(repo, base, [], now=now)
    reader = read_snapshot if read_snapshot is not None else intake.read_private_match_snapshot
    memory, checkpoint = reader(os.environ.get("GROSSES_ONDES_INTAKE_READ_TOKEN", ""))
    hints = matches.hints(memory, checkpoint, today=scheduler.day_for(now))
    return reserve_hints(repo, base, hints, now=now)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--main-sha", required=True)
    parser.add_argument("--phase", choices=("reserve", "complete"), required=True)
    parser.add_argument("--qid")
    parser.add_argument("--mbid")
    sources = parser.add_mutually_exclusive_group()
    sources.add_argument("--directory", action="store_true")
    sources.add_argument("--matches", action="store_true")
    parser.add_argument("--scheduled", action="store_true")
    parser.add_argument("--reserved-at", type=int)
    args = parser.parse_args()
    now = int(time.time())
    scope.require(not args.scheduled or (args.directory and args.phase == "reserve"))
    if args.phase == "reserve":
        if args.matches:
            scope.require(args.qid is None and args.mbid is None)
            report = reserve_matches(args.repo, args.main_sha, now=now)
        elif args.directory:
            scope.require(args.qid is None and args.mbid is None)
            report = reserve_directory(args.repo, args.main_sha, now=now,
                                       scheduled=args.scheduled)
        else:
            report = reserve(args.repo, args.main_sha, args.qid, args.mbid, now=now)
    else:
        scope.require(not args.directory and not args.matches and args.reserved_at is not None)
        report = finish(args.repo, args.main_sha, args.qid, args.mbid,
                        reserved_at=args.reserved_at, now=now)
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
