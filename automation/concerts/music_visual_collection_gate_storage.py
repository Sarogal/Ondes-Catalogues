"""Prepare the private graphic gate on an authenticated pinned checkout.

No network, no remote write and no authorization to download. Commit, push,
readback, and job serialization belong to the production controller.
"""
from pathlib import Path

import music_visual_collection_gate as gate
import music_visual_asset_storage as assets
from scripts import musicbrainz_match_storage as private
from scripts import music_publisher_registry_git as git_store

TARGET = "automation/concerts/intake/music-logo-collection-gate.json"
MAX_BYTES = 8 * 1024 * 1024


def load(repo, base, *, allow_bootstrap=False):
    repo = Path(repo).resolve()
    private.check_checkout(repo,base)
    raw = assets._committed(repo,base,TARGET)
    assets._target(repo,TARGET,raw)
    if raw is None:
        gate.require(allow_bootstrap is True and not git_store.git(
            repo,"log","--first-parent","--full-history","--no-renames",
            "-1","--format=%H",base,"--",TARGET).strip())
        return gate.empty(),None
    gate.require(len(raw) <= MAX_BYTES)
    return gate.validate(git_store.decode(raw)),raw


def write(repo, base, prior, state):
    repo = Path(repo).resolve()
    gate.validate(state)
    payload = git_store.encode(state)
    gate.require(len(payload) <= MAX_BYTES)
    private.check_checkout(repo,base)
    gate.require(assets._committed(repo,base,TARGET) == prior)
    if prior is None:
        gate.require(not git_store.git(repo,"log","--first-parent","--full-history",
            "--no-renames","-1","--format=%H",base,"--",TARGET).strip())
    target = assets._target(repo,TARGET,prior)
    private.write_atomic(target,payload)
    gate.require(target.read_bytes() == payload)


def reserve(repo, base, selected, *, now, run_id, run_attempt, mode="preview",
            allow_bootstrap=False):
    gate.require(mode in ("preview","write"))
    state,raw = load(repo,base,allow_bootstrap=allow_bootstrap)
    updated,ticket = gate.reserve(state,selected,now=now,run_id=run_id,
                                  run_attempt=run_attempt)
    if ticket is not None and mode == "write":
        write(repo,base,raw,updated)
    return ticket


def finish(repo, base, ticket, *, now, run_id, run_attempt, outcome, retry_after=0):
    state,raw = load(repo,base)
    updated = gate.finish(state,ticket,now=now,run_id=run_id,
                          run_attempt=run_attempt,outcome=outcome,retry_after=retry_after)
    write(repo,base,raw,updated)


def abandon(repo, base, *, now):
    state,raw = load(repo,base)
    write(repo,base,raw,gate.abandon(state,now=now))
