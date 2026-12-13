"""Private visual encyclopedia storage, explicit initialization only.

Caller must authenticate and pin a fresh private origin/main checkout and
hold serialization. No commit, push, network access, production activation
or automatic repair of deleted state. Existing admission memories are not
changed. This first storage profile reads and initializes the visual
metadata sidecar only; committing validated enrichment is a later step.
"""
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as git_store
from scripts import musicbrainz_match_storage as match
from scripts import music_visual_encyclopedia as visual

TARGET="automation/concerts/intake/music-visual-encyclopedia.json"
MAX_BYTES=48_000_000


def load(repo,base,*,allow_bootstrap=False):
    scope.require(type(allow_bootstrap) is bool)
    repo=Path(repo).resolve()
    match.check_checkout(repo,base)
    row=git_store.git(repo,"ls-tree","-z",base,"--",TARGET)
    if not row:
        scope.require(allow_bootstrap and not git_store.git(
            repo,"log","--first-parent","--full-history","--no-renames",
            "-1","--format=%H",base,"--",TARGET).strip())
        raw=None
        state=visual.empty()
    else:
        scope.require(row.endswith(b"\0") and row.count(b"\0")==1)
        metadata,name=row[:-1].split(b"\t",1)
        mode,kind,oid=metadata.decode("ascii").split()
        scope.require(mode=="100644" and kind=="blob" and name.decode()==TARGET
                      and git_store.SHA.fullmatch(oid))
        size=int(git_store.git(repo,"cat-file","-s",oid))
        scope.require(0<size<=MAX_BYTES)
        raw=git_store.git(repo,"cat-file","blob",oid)
        scope.require(len(raw)==size)
        state=git_store.decode(raw)
    visual.validate(state)
    target=repo/TARGET
    for part in reversed(target.parents):
        if part!=repo and repo in part.parents:
            scope.require(part.is_dir() and not part.is_symlink())
    scope.require(not target.is_symlink())
    if raw is None:
        scope.require(not target.exists())
    else:
        scope.require(target.is_file() and target.stat().st_size==len(raw)
                      and target.read_bytes()==raw)
    return state,raw


def run(repo,base,*,mode="preview"):
    scope.require(mode in ("preview","bootstrap"))
    repo=Path(repo).resolve()
    with match.stage("visual_storage_preflight"):
        state,raw=load(repo,base,allow_bootstrap=True)
    created=False
    if mode=="bootstrap" and raw is None:
        with match.stage("visual_storage_recheck"):
            current,current_raw=load(repo,base,allow_bootstrap=True)
            scope.require(current==state and current_raw is None)
            payload=git_store.encode(state)
            scope.require(0<len(payload)<=MAX_BYTES)
        with match.stage("visual_storage_local_initialization"):
            match.write_atomic(repo/TARGET,payload)
            scope.require(git_store.git(repo,"status","--porcelain",
                          "--untracked-files=all").decode()=="?? "+TARGET+"\n"
                          and (repo/TARGET).read_bytes()==payload)
            git_store.pinned_main(repo,base)
            created=True
    return {"mode":mode,"initializationNeeded":raw is None,
            "preparedNewFiles":int(created),"observations":visual.counts(state),
            "networkRequests":0,"productionWrites":0,"commitsPerformed":0,
            "pushesPerformed":0,"networkQualificationAllowed":False,
            "eventPublicationAllowed":False}
