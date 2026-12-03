"""Prepare two coherent private archive memories, then publish them atomically.

Trusted caller must verify the official dated archive and hold the private
intake lock. This module verifies archive bytes via both complete scans.
No artist API, admission, or public catalogue writes. Preview is default;
never rebuild missing history, never force, rebase or retry a failed push.
"""
import datetime as dt
import hashlib
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts import musicbrainz_match_storage as match
from scripts import musicbrainz_match_history as history
from scripts import musicbrainz_batch_genre_screen as screen
from scripts import musicbrainz_genre_screen_snapshot as snapshot
from scripts import music_publisher_registry_git as git_store
from scripts import music_wikidata_remote_lease as remote
from scripts import musicbrainz_batch_pilot_storage as batch
from scripts import music_wikidata_shared_gate_storage as shared

PATHS = sorted((match.TARGET, match.GENRE_TARGET))


def run(repo, base, archive, expected_sha, *, today, mode="preview", before_commit=None):
    scope.require(type(today) is dt.date and history.digest(expected_sha)
                  and mode in ("preview", "refresh")
                  and (before_commit is None or callable(before_commit) and mode == "refresh"))
    repo = Path(repo).resolve()
    match.check_checkout(repo,base)
    scope.require(remote.remote_head(repo)==base)
    envelope,_ = batch.load(repo,base)
    gate,_ = shared.load(repo,base)
    scope.require(envelope["pilot"]["reservation"] is None and gate["reservation"] is None)
    source = match.committed_bytes(repo,base,match.SOURCE)
    previous = {p:match.committed_bytes(repo,base,p) for p in PATHS}
    scope.require(source is not None and all(v is not None for v in previous.values()))
    targets = {p:match.check_target(repo,previous[p],p) for p in PATHS}
    old_history = git_store.decode(previous[match.TARGET])
    old_screen = git_store.decode(previous[match.GENRE_TARGET])
    history.validate(old_history)
    snapshot.validate(old_screen)
    state = git_store.decode(source)
    input_sha = hashlib.sha256(source).hexdigest()
    pairs = match.research.hints(state,today=today)
    identities = match.research.reconcile(state,today=today,archive=archive,expected_sha=expected_sha)
    genres = screen.screen(state,today=today,archive=archive,expected_sha=expected_sha)
    scope.require(identities["sourceSha256"]==genres["sourceSha256"]==expected_sha
                  and identities["candidatePairs"]==genres["candidatePairs"]==len(pairs)
                  and identities["rowsScanned"]==genres["rowsScanned"]
                  and len(identities["matchedPairs"])==genres["matchedPairsCount"])
    new_history = history.incorporate(old_history,identities,today=today,input_sha=input_sha)
    new_screen = snapshot.replace(old_screen,genres,today=today,input_sha=input_sha,eligible_pairs=pairs)
    scope.require({history.pair_key(p["wikidataId"],p["musicbrainzId"])
                   for p in genres["privateCandidates"]} <= set(new_history["latest"]["matchedKeys"]))
    payloads = {match.TARGET:git_store.encode(new_history),match.GENRE_TARGET:git_store.encode(new_screen)}
    scope.require(all(0<len(v)<=match.MAX_BYTES for v in payloads.values()))
    changed = [p for p in PATHS if payloads[p]!=previous[p]]
    match.check_checkout(repo,base)
    scope.require(remote.remote_head(repo)==base)
    for p in PATHS:
        match.check_target(repo,previous[p],p)
    if changed and mode=="refresh":
        # Trusted orchestrator may recheck cross-repository locks and archive
        # freshness after the long scans, before any local or remote write.
        if before_commit is not None:
            before_commit()
            match.check_checkout(repo,base)
            scope.require(remote.remote_head(repo)==base)
            for p in PATHS:
                match.check_target(repo,previous[p],p)
        for p in changed:
            match.write_atomic(targets[p],payloads[p])
        status = "".join(" M "+p+"\n" for p in changed).encode()
        diff = "".join("M\t"+p+"\n" for p in changed).encode()
        scope.require(git_store.git(repo,"status","--porcelain","--untracked-files=all")==status)
        git_store.git(repo,"add","--sparse","--",*changed)
        scope.require(git_store.git(repo,"diff","--cached","--name-status")==diff)
        git_store.git(repo,"commit","-m","data(music): coherent private archive refresh")
        head = git_store.git(repo,"rev-parse","HEAD").decode().strip()
        scope.require(git_store.SHA.fullmatch(head)
                      and git_store.git(repo,"rev-list","--parents","-n","1",head).decode().split()==[head,base]
                      and git_store.git(repo,"diff","--name-status",base,head)==diff
                      and remote.remote_head(repo)==base)
        git_store.git(repo,"push","origin",head+":refs/heads/main")
        git_store.git(repo,"fetch","--no-tags","origin","refs/heads/main:refs/remotes/origin/main")
        match.check_checkout(repo,head)
        scope.require(remote.remote_head(repo)==head
                      and all(match.committed_bytes(repo,head,p)==payloads[p] for p in PATHS)
                      and match.committed_bytes(repo,head,match.SOURCE)==source)
    return dict(snapshot.metrics(new_screen),mode=mode,rowsScanned=genres["rowsScanned"],
                historicalPairs=len(new_history["history"]),changedFiles=len(changed),
                historyWritten=bool(changed and mode=="refresh"))
