"""Protected discovery adapter, inactive until all Wikidata lanes are connected.

The trusted orchestrator must acquire a discovery receipt from a fresh,
authenticated private checkout. This adapter runs the existing collector on
temporary copies of committed inputs, with no inherited Git credentials.
The validated checkpoint and lease completion share a single private commit.
No workflow invokes this adapter yet.
"""
import datetime as dt
import math
import os
from pathlib import Path
import sys
import tempfile

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as git_store
from scripts import musicbrainz_match_storage as match
from scripts import music_wikidata_hold_audit as audit
from scripts import music_wikidata_remote_lease as remote
from scripts import music_wikidata_bounded_process as bounded
from scripts import music_wikidata_lane_preflight as preflight

OUTCOMES = {"page_ingested", "service_held", "invalid_page_held",
            "cooldown", "initial_genre_scan_complete"}


def validate_checkpoint(previous, payload, *, now, reserved_at):
    scope.require(type(payload) is bytes and 0 < len(payload) <= match.MAX_BYTES)
    old, new = git_store.decode(previous), git_store.decode(payload)
    for state in (old, new):
        scope.require(state["schema"] == audit.DISCOVERY_SCHEMA
                      and state["publicationAllowed"] is False
                      and type(state["approvalsProposed"]) is int
                      and state["approvalsProposed"] == 0
                      and isinstance(state["pages"], dict)
                      and type(state["nextGenreIndex"]) is int and state["nextGenreIndex"] >= 0
                      and type(state["successfulPages"]) is int
                      and state["successfulPages"] >= len(state["pages"]))
        for qid, page in state["pages"].items():
            scope.require(page["schema"] == "grossesondes.music.wikidata-page.v1"
                          and page["genreQid"] == qid and type(page["complete"]) is bool
                          and page["publicationAllowed"] is False
                          and type(page["approvalsProposed"]) is int and page["approvalsProposed"] == 0)
        research = state["research"]
        scope.require(research["schema"] == "grossesondes.music.festival-wikidata-research.v1"
                      and research["publicationAllowed"] is False
                      and type(research["approvalsProposed"]) is int
                      and research["approvalsProposed"] == 0
                      and isinstance(research["wikidataCandidates"], dict))
    scope.require(set(old["research"]["wikidataCandidates"])
                  <= set(new["research"]["wikidataCandidates"]))
    outcome = new["lastOutcome"]
    scope.require(outcome in OUTCOMES)
    if outcome == "page_ingested":
        changed = {k for k in new["pages"] if new["pages"][k] != old["pages"].get(k)}
        scope.require(new["successfulPages"] == old["successfulPages"] + 1
                      and set(old["pages"]) <= set(new["pages"]) and len(changed) == 1)
    else:
        scope.require(new["successfulPages"] == old["successfulPages"]
                      and new["pages"] == old["pages"]
                      and new["nextGenreIndex"] == old["nextGenreIndex"])
    if outcome in ("cooldown", "initial_genre_scan_complete"):
        scope.require(new["lastAttempt"] == old["lastAttempt"]
                      and new["notBefore"] == old["notBefore"])
    else:
        attempt = audit.instant(new["lastAttempt"])
        scope.require(reserved_at - 1 <= attempt <= now
                      and (old["lastAttempt"] is None or
                           attempt >= audit.instant(old["lastAttempt"]))
                      and audit.instant(new["notBefore"]) >= attempt+3600)
    if new["notBefore"] is None:
        return 0
    parsed = dt.datetime.fromisoformat(new["notBefore"])
    scope.require(parsed.tzinfo is not None)
    return max(0, math.ceil(parsed.timestamp()) - now)


def execute(receipt, public_repo, public_base, *, clock):
    """Run actual bounded discovery only with an already-acquired receipt."""
    scope.require(receipt._ticket["lane"] == "discovery")
    public_repo = Path(public_repo).resolve()
    private_repo, base = receipt._repo, receipt._base
    scope.require(public_repo != private_repo
                  and git_store.git(public_repo, "remote", "get-url", "origin")
                  .decode().strip() in preflight.PUBLIC_ORIGINS)
    preflight.publisher.load(public_repo, public_base)
    scope.require(remote.remote_head(public_repo) == public_base)
    match.check_checkout(private_repo, base)
    previous = match.committed_bytes(private_repo, base, match.SOURCE)
    encyclopedia = match.committed_bytes(private_repo, base, match.ENCYCLOPEDIA)
    festival_oid = git_store.blob_at(public_repo, public_base, git_store.FESTIVALS_PATH)
    scope.require(previous is not None and encyclopedia is not None and festival_oid is not None)
    festival_size = int(git_store.git(public_repo, "cat-file", "-s", festival_oid))
    scope.require(0 < festival_size <= match.MAX_BYTES)
    festivals = git_store.git(public_repo, "cat-file", "blob", festival_oid)
    scope.require(len(festivals) == festival_size)
    archive_oid = git_store.blob_at(public_repo, public_base, git_store.FESTIVAL_HISTORY_PATH)
    scope.require(archive_oid is not None)
    archive = git_store.encode(git_store.read_blob(public_repo, archive_oid))
    with tempfile.TemporaryDirectory(prefix="music-discovery-") as folder:
        root = Path(folder)
        for name, raw in (("state.json", previous), ("encyclopedia.json", encyclopedia),
                          ("festivals.json", festivals), ("festival-history.json", archive)):
            (root / name).write_bytes(raw)
        script = public_repo / "automation/concerts/wikidata_music_cycle.py"
        argv = [sys.executable, str(script), "--encyclopedia", str(root / "encyclopedia.json"),
                "--festivals", str(root / "festivals.json"), "--archive", str(root / "festival-history.json"),
                "--state", str(root / "state.json"),
                "--limit", "100"]
        env = {"PATH": os.defpath, "HOME": str(root), "LC_ALL": "C.UTF-8",
               "PYTHONDONTWRITEBYTECODE": "1"}
        def read_result():
            path = root / "state.json"
            scope.require(path.is_file() and not path.is_symlink()
                          and 0 < path.stat().st_size <= match.MAX_BYTES)
            payload = path.read_bytes()
            delay = validate_checkpoint(previous, payload, now=clock(),
                                        reserved_at=receipt._ticket["reservedAt"])
            return payload, delay
        def checkpoint(prior, result):
            scope.require(prior == previous)
            validate_checkpoint(prior, result, now=clock(),
                                reserved_at=receipt._ticket["reservedAt"])
            return result
        with tempfile.TemporaryFile(dir=root) as output:
            result = bounded.operation(receipt, "discovery", argv, cwd=public_repo,
                                       output=output, clock=clock, read_result=read_result,
                                       discovery_checkpoint=checkpoint, env=env)
    return {"status": git_store.decode(result)["lastOutcome"],
            "eventPublicationAllowed": False}
