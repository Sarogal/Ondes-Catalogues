"""Protected targeted Wikidata adapter, not yet selected by the autonomous cycle.

The caller holds the existing intake and Publisher locks. Only committed
inputs reach the isolated subprocess, which has no Git credentials. The
parent replays the bounded raw transcript locally and validates the exact
single admission or failure-memory transition before committing with the
one-use shared lease. Never publish events or expose artist data in logs.
"""
import datetime as dt
from pathlib import Path
import os
import sys
import tempfile
from urllib.error import HTTPError, URLError
from zoneinfo import ZoneInfo

from scripts import concert_artist_scope_contract as scope
from scripts import music_targeted_single_source_review as review
from scripts import music_targeted_admission_plan as planner
from scripts import music_targeted_review_attempts as attempts
from scripts import music_wikidata_lane_preflight as preflight
from scripts import music_wikidata_remote_lease as remote
from scripts import music_wikidata_bounded_process as bounded
from scripts import music_publisher_registry_git as git_store
from scripts import musicbrainz_match_storage as match
from scripts import music_pilot_memory_bootstrap as memories
from scripts import music_booking_roster_nominations as booking
from scripts import music_wacken_roster_nominations as wacken
from scripts import music_summer_breeze_roster_nominations as summer_breeze
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre

MAX_TRANSCRIPT = 3_000_000


def inputs(public, public_base, private, private_base, *, today=None):
    match.check_checkout(private, private_base)
    scope.require(public != private and git_store.git(public, "remote", "get-url", "origin")
                  .decode().strip() in preflight.PUBLIC_ORIGINS
                  and remote.remote_head(public) == public_base
                  and remote.remote_head(private) == private_base)
    reciprocal = preflight.publisher.load(public, public_base)["admissions"]
    single, _ = memories.single_load(private, private_base)
    def read(path):
        raw = match.committed_bytes(private, private_base, path)
        scope.require(raw is not None)
        return git_store.decode(raw)
    archive = planner.committed_archive(public, public_base)
    labels = booking.committed_names(public, public_base, private, private_base,
                                     today=today, archive=archive) if today is not None else []
    festival_labels = wacken.committed_names(public, public_base, private, private_base,
                                             today=today, archive=archive) if today is not None else []
    summer_labels = summer_breeze.committed_names(public, public_base, private, private_base,
                                                 today=today, archive=archive) if today is not None else []
    if today is not None:
        archive = booking.archive_roster.attach(public, public_base, private, private_base, archive, today=today)
    return (read(match.INTAKE_REGISTRY), read(match.NAME_RESEARCH), single, reciprocal,
            planner.committed_festivals(public, public_base), archive, labels, festival_labels, summer_labels)


def collect(args, *, today, request):
    rows = []
    def capture(params):
        scope.require(len(rows) < 3)
        response = request(params)
        rows.append({"params": params.copy(), "response": response})
        return response
    try:
        review.review(*args, today=today, request=capture, genre_attested=genre)
    except (HTTPError, URLError, OSError, TimeoutError,
            review.directory.mb.DirectoryServiceError) as exc:
        header = (exc.headers.get("Retry-After") if isinstance(exc, HTTPError) and exc.headers
                  else getattr(exc, "retry_header", None))
        # Keep the header only in the private bounded transcript; do not log it.
        scope.require(header is None or isinstance(header, str) and len(header) <= 128)
        return {"rows": [], "held": True, "retryHeader": header}
    return {"rows": rows, "held": False, "retryHeader": None}


def replay(args, transcript, *, today, target, now):
    scope.require(isinstance(transcript, dict)
                  and set(transcript) == {"rows", "held", "retryHeader"}
                  and type(transcript["held"]) is bool
                  and isinstance(transcript["rows"], list) and len(transcript["rows"]) <= 3)
    if transcript["held"]:
        scope.require(not transcript["rows"] and (transcript["retryHeader"] is None
                      or isinstance(transcript["retryHeader"], str)
                      and len(transcript["retryHeader"]) <= 128))
        return {"status": "service_held"}, review.directory.retry_delay(transcript["retryHeader"], now)
    scope.require(transcript["retryHeader"] is None)
    rows = iter(transcript["rows"])
    def recorded(params):
        row = next(rows, None)
        scope.require(isinstance(row, dict) and set(row) == {"params", "response"}
                      and row["params"] == params and isinstance(row["response"], dict))
        return row["response"]
    result = review.review(*args, today=today, request=recorded, genre_attested=genre)
    scope.require(next(rows, None) is None and result["eventPublicationAllowed"] is False
                  and result["persistencePerformed"] is False)
    qid = target["wikidataIdHint"]
    if result["status"] == "admission_proposed":
        old, new = args[2], result["registry"]
        remote.validate_single_addition(git_store.encode(old), git_store.encode(new))
        key = "wikidata:" + qid
        scope.require(set(new["artists"]) - set(old["artists"]) == {key}
                      and scope.exact(new["artists"][key]["name"]) == scope.exact(target["artistNameHint"])
                      and new["artists"][key]["admittedAt"] == today.isoformat()
                      and result["nameMemory"] == args[1])
    else:
        scope.require(result["status"] in attempts.OUTCOMES and result["registry"] == args[2])
        attempts.validate_transition(args[1], result["nameMemory"], qid=qid,
                                     outcome=result["status"], today=today)
    return result, 0


def execute(receipt, public_repo, public_base, *, clock):
    scope.require(receipt._ticket["lane"] == "name_research")
    public, private, base = Path(public_repo).resolve(), receipt._repo, receipt._base
    today = dt.datetime.fromtimestamp(receipt._ticket["reservedAt"],
                                      ZoneInfo("Europe/Paris")).date()
    args = inputs(public, public_base, private, base, today=today)
    report = planner.plan(*args, today=today, limit=1, route="wikidata_only")
    scope.require(len(report["candidates"]) == 1)
    target = report["candidates"][0]
    with tempfile.TemporaryDirectory(prefix="music-targeted-") as folder:
        root = Path(folder)
        source, output = root / "inputs.json", root / "transcript.json"
        source.write_bytes(git_store.encode({"inputs": list(args), "today": today.isoformat()}))
        argv = [sys.executable, "-m", "scripts.music_wikidata_protected_targeted",
                str(source), str(output)]
        env = {"PATH": os.defpath, "HOME": str(root), "LC_ALL": "C.UTF-8",
               "PYTHONDONTWRITEBYTECODE": "1", "GIT_CONFIG_NOSYSTEM": "1"}
        def operation():
            scope.require(remote.remote_head(public) == public_base)
            with tempfile.TemporaryFile(dir=root) as log:
                bounded.run(argv, cwd=public, output=log, env=env,
                    timeout=bounded.budget("name_research",
                        remaining=receipt._ticket["reservedAt"]+remote.gate.TTL-clock()))
            scope.require(output.is_file() and not output.is_symlink()
                          and 0 < output.stat().st_size <= MAX_TRANSCRIPT
                          and remote.remote_head(public) == public_base)
            return replay(args, git_store.decode(output.read_bytes()), today=today,
                          target=target, now=clock())
        def checkpoint(result):
            scope.require(remote.remote_head(public) == public_base)
            if result["status"] == "service_held":
                return None, None
            if result["status"] == "admission_proposed":
                old, new, kind = args[2], result["registry"], "single"
            else:
                old, new, kind = args[1], result["nameMemory"], "name"
            def verify(previous, _):
                scope.require(git_store.decode(previous) == old)
                return git_store.encode(new)
            return kind, verify
        result = receipt.execute(operation, clock=clock, targeted_checkpoint=checkpoint)
    return {"targetedOutcome": result["status"],
            "admissionsAdded": int(result["status"] == "admission_proposed"),
            "serviceHeld": result["status"] == "service_held",
            "eventPublicationAllowed": False}


def main():
    source, output = map(Path, sys.argv[1:])
    data = git_store.decode(source.read_bytes())
    today = dt.date.fromisoformat(data["today"])
    transcript = collect(data["inputs"], today=today, request=review.directory.Client())
    payload = git_store.encode(transcript)
    scope.require(0 < len(payload) <= MAX_TRANSCRIPT)
    output.write_bytes(payload)


if __name__ == "__main__":
    main()
