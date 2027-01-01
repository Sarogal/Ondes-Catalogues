"""Protected adapter for the existing private Wikidata name directory.

Not activated by a workflow. The trusted orchestrator must first acquire
the shared lease, then call this adapter in the same process. Only committed
registry and directory inputs are copied to the credential-free subprocess.
"""
import datetime as dt
import os
from pathlib import Path
from zoneinfo import ZoneInfo
import sys
import tempfile

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as git_store
from scripts import music_targeted_admission_plan as targeted
from scripts import musicbrainz_match_storage as match
from scripts import music_wikidata_hold_audit as audit
from scripts import music_wikidata_remote_lease as remote
from scripts import music_wikidata_bounded_process as bounded
from scripts import music_wikidata_lane_preflight as preflight
from scripts import music_wikidata_name_review_hints as review_hints
from scripts import music_targeted_review_attempts as review_attempts
from scripts import music_logo_backfill as logo_backfill
from scripts import music_booking_roster_nominations as booking
from scripts import music_wacken_roster_nominations as wacken
from scripts import music_summer_breeze_roster_nominations as summer_breeze

MAX_NAMES = 24


def validate_checkpoint(previous, payload, *, now, reserved_at):
    scope.require(type(payload) is bytes and 0 < len(payload) <= match.MAX_BYTES)
    old, new = git_store.decode(previous), git_store.decode(payload)
    for state in (old, new):
        scope.require(state["schema"] == audit.NAME_SCHEMA
                      and state["publicationAllowed"] is False
                      and type(state["approvalsProposed"]) is int
                      and state["approvalsProposed"] == 0
                      and isinstance(state["entries"], dict))
        for key, entry in state["entries"].items():
            scope.require(isinstance(key, str) and bool(key)
                          and entry["identityVerified"] is False
                          and entry["publicationAllowed"] is False)
            if "directoryReviewHints" in entry:
                scope.require(entry["status"] == "hypothesis"
                              and review_hints.contract.qid(entry.get("qid")))
                if entry["directoryReviewHints"] is not None:
                    review_hints.validate(entry["directoryReviewHints"])
    scope.require(logo_backfill.read(old) == logo_backfill.read(new)
                  and (logo_backfill.FIELD in old) == (logo_backfill.FIELD in new))
    scope.require(review_attempts.read(old) == review_attempts.read(new)
                  and (review_attempts.FIELD in old) == (review_attempts.FIELD in new))
    scope.require(set(old["entries"]) <= set(new["entries"]))
    checked = new["namesChecked"]
    scope.require(type(checked) is int and 0 <= checked <= MAX_NAMES)
    changed = {k for k, v in new["entries"].items() if old["entries"].get(k) != v}
    scope.require(len(changed) <= checked)
    day = dt.date.fromisoformat(new["asOf"])
    scope.require(new["asOf"] == day.isoformat()
                  and dt.date.fromisoformat(old["asOf"]) <= day
                  <= dt.datetime.fromtimestamp(now, dt.timezone.utc).date()+dt.timedelta(days=1))
    failure, cursor = new["serviceFailureKind"], new["serviceRetryAfterKey"]
    until = audit.scheduler.timestamp(new["serviceNotBefore"])
    observed = audit.scheduler.timestamp(new["serviceHoldObservedAt"])
    old_until = audit.scheduler.timestamp(old.get("serviceNotBefore", 0))
    old_observed = audit.scheduler.timestamp(old.get("serviceHoldObservedAt", 0))
    scope.require(observed <= now + 1 and until >= observed)
    if failure is None:
        scope.require(cursor is None and observed == until == 0)
    else:
        scope.require(isinstance(failure, str) and bool(failure)
                      and isinstance(cursor, str) and bool(cursor)
                      and until >= observed+3600)
    if checked == 0:
        scope.require(new["entries"] == old["entries"]
                      and failure == old["serviceFailureKind"]
                      and cursor == old["serviceRetryAfterKey"])
        if old.get("serviceNotBefore") is not None:
            scope.require(until == old_until and observed == old_observed)
        elif failure is not None:
            scope.require(reserved_at <= observed <= now+1)
    else:
        scope.require(reserved_at >= old_until)
        if failure is not None:
            scope.require(reserved_at <= observed <= now+1)
    return max(0, until-now)


def execute(receipt, public_repo, public_base, *, clock):
    scope.require(receipt._ticket["lane"] == "name_research")
    public_repo = Path(public_repo).resolve()
    private_repo, base = receipt._repo, receipt._base
    scope.require(public_repo != private_repo
                  and git_store.git(public_repo, "remote", "get-url", "origin")
                  .decode().strip() in preflight.PUBLIC_ORIGINS)
    preflight.publisher.load(public_repo, public_base)
    scope.require(remote.remote_head(public_repo) == public_base)
    match.check_checkout(private_repo, base)
    previous = match.committed_bytes(private_repo, base, match.NAME_RESEARCH)
    registry = match.committed_bytes(private_repo, base, match.INTAKE_REGISTRY)
    scope.require(previous is not None and registry is not None)
    scope.require(git_store.decode(registry)["schema"] == "grossesondes.concert.intake.v1")
    festival_oid = git_store.blob_at(public_repo, public_base, git_store.FESTIVALS_PATH)
    scope.require(festival_oid is not None)
    festivals = git_store.encode(git_store.read_blob(public_repo, festival_oid))
    history = targeted.committed_archive(public_repo, public_base)
    scope.require(history is not None)
    today = dt.datetime.fromtimestamp(receipt._ticket["reservedAt"],
                                      ZoneInfo("Europe/Paris")).date()
    booking_names = booking.committed_names(public_repo, public_base, private_repo, base,
                                            today=today, archive=history)
    wacken_names = wacken.committed_names(public_repo, public_base, private_repo, base,
                                         today=today, archive=history)
    summer_names = summer_breeze.committed_names(public_repo, public_base, private_repo, base,
                                                  today=today, archive=history)
    scope.require(remote.remote_head(public_repo) == public_base)
    history = booking.archive_roster.attach(public_repo, public_base, private_repo, base, history, today=today)
    scope.require(remote.remote_head(public_repo) == public_base)
    archive = git_store.encode(history)
    with tempfile.TemporaryDirectory(prefix="music-name-") as folder:
        root = Path(folder)
        (root / "registry.json").write_bytes(registry)
        (root / "names.json").write_bytes(previous)
        (root / "festivals.json").write_bytes(festivals)
        (root / "festival-history.json").write_bytes(archive)
        script = public_repo / "automation/concerts/open_world_wikidata.py"
        argv = [sys.executable, str(script), "--registry", str(root / "registry.json"),
                "--out", str(root / "names.json"), "--festivals", str(root / "festivals.json"),
                "--archive", str(root / "festival-history.json")]
        if booking_names:
            (root / "booking-names.json").write_bytes(git_store.encode(booking_names))
            argv += ["--booking-names", str(root / "booking-names.json")]
        if wacken_names:
            (root / "wacken-names.json").write_bytes(git_store.encode(wacken_names))
            argv += ["--wacken-names", str(root / "wacken-names.json")]
        if summer_names:
            (root / "summer-breeze-names.json").write_bytes(git_store.encode(summer_names))
            argv += ["--summer-breeze-names", str(root / "summer-breeze-names.json")]
        env = {"PATH": os.defpath, "HOME": str(root), "LC_ALL": "C.UTF-8",
               "PYTHONDONTWRITEBYTECODE": "1"}
        def read_result():
            path = root / "names.json"
            scope.require(path.is_file() and not path.is_symlink()
                          and 0 < path.stat().st_size <= match.MAX_BYTES)
            payload = path.read_bytes()
            return payload, validate_checkpoint(previous, payload, now=clock(),
                                               reserved_at=receipt._ticket["reservedAt"])
        def checkpoint(prior, result):
            scope.require(prior == previous)
            validate_checkpoint(prior, result, now=clock(),
                                reserved_at=receipt._ticket["reservedAt"])
            return result
        with tempfile.TemporaryFile(dir=root) as output:
            result = bounded.operation(receipt, "name_research", argv, cwd=public_repo,
                                       output=output, clock=clock, read_result=read_result,
                                       name_checkpoint=checkpoint, env=env)
    state = git_store.decode(result)
    return {"namesChecked": state["namesChecked"],
            "serviceHeld": state["serviceFailureKind"] is not None,
            "eventPublicationAllowed": False}
