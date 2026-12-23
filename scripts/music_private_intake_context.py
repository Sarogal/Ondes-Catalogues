"""Authenticated, disposable checkout boundary for the private intake runner.

The writable intake checkout and the trusted musical snapshot must NEVER be
the same worktree. The runner's actual code and intake bases must match the
two independently fetched main snapshots. This helper performs no writes.
"""
import base64
import os
from pathlib import Path

from scripts import music_publisher_registry_git as storage
from scripts import musicbrainz_match_storage as match
from scripts import music_wikidata_lane_preflight as public_store
from scripts.music_publisher_authenticated_snapshot import Snapshot
from scripts.concert_artist_scope_contract import require


def _checkout_base(root, origins):
    require(Path(storage.git(root, "rev-parse", "--show-toplevel")
                 .decode().strip()).resolve() == root)
    require(storage.git(root, "remote", "get-url", "origin").decode().strip()
            in origins)
    return storage.pinned_main(root, storage.git(root, "rev-parse", "HEAD").decode().strip())


def _enable_read_auth(private):
    token = os.environ.get("GROSSES_ONDES_INTAKE_READ_TOKEN", "")
    require(os.environ.get("CLOUD_ENABLED") == "enabled"
            and os.environ.get("GROSSES_ONDES_CONCERTS_MUSIC_PUBLISH") == "enabled"
            and os.environ.get("GROSSES_ONDES_CONCERTS_AUTOREVIEW") == "enabled"
            and bool(token.strip()))
    origin = storage.git(private, "remote", "get-url", "origin").decode().strip()
    require(origin in match.ORIGINS)
    # Match the actual checkout URL exactly (.git and non-.git differ).
    header = base64.b64encode(("x-access-token:" + token).encode()).decode()
    os.environ.update(GIT_CONFIG_COUNT="1",
                      GIT_CONFIG_KEY_0="http." + origin + ".extraheader",
                      GIT_CONFIG_VALUE_0="AUTHORIZATION: basic " + header,
                      GIT_TERMINAL_PROMPT="0")


def load(args, *, code_root, live_root, committed=False):
    """No opt-in flags -> old route; the trusted workflow must pass both flags.

    Explicit flags are required as well as the three existing/opt-in switches
    and a read-only secret. Missing a checkout never silently downgrades.
    """
    public, private = args.music_public_checkout, args.music_private_checkout
    if public is None and private is None:
        return None
    require(public is not None and private is not None)
    public, private = public.resolve(), private.resolve()
    code_root, live_root = Path(code_root).resolve(), Path(live_root).resolve()
    roots = (public, private, code_root, live_root)
    require(len(set(roots)) == len(roots)
            and all(not a.is_relative_to(b) for a in roots for b in roots if a != b))
    _enable_read_auth(private)
    pb = _checkout_base(public, public_store.PUBLIC_ORIGINS)
    vb = _checkout_base(private, match.ORIGINS)
    snapshot = Snapshot(public, pb, private, vb)
    if committed:
        check_live_commit(snapshot, code_root=code_root, live_root=live_root)
    else:
        check_live_bases(snapshot, code_root=code_root, live_root=live_root)
    return snapshot


def check_live_bases(snapshot, *, code_root, live_root):
    require(_checkout_base(Path(code_root).resolve(), public_store.PUBLIC_ORIGINS)
            == snapshot.public_base
            and _checkout_base(Path(live_root).resolve(), match.ORIGINS)
            == snapshot.private_base)
    snapshot.check_heads()


def check_live_commit(snapshot, *, code_root, live_root):
    """Only one newly created private commit on the exact authenticated base."""
    live = Path(live_root).resolve()
    require(_checkout_base(Path(code_root).resolve(), public_store.PUBLIC_ORIGINS)
            == snapshot.public_base
            and Path(storage.git(live, "rev-parse", "--show-toplevel")
                     .decode().strip()).resolve() == live
            and storage.git(live, "remote", "get-url", "origin").decode().strip()
            in match.ORIGINS
            and storage.git(live, "rev-parse", "refs/remotes/origin/main")
            .decode().strip() == snapshot.private_base
            and storage.git(live, "rev-parse", "--is-shallow-repository").strip() == b"false")
    parts = storage.git(live, "rev-list", "--parents", "-n", "1", "HEAD").decode().split()
    require(len(parts) == 2 and storage.SHA.fullmatch(parts[0])
            and parts[1] == snapshot.private_base)
    snapshot.check_heads()
    return parts[0]


def assert_external_outputs(snapshot, *paths):
    for path in paths:
        require(not path.is_symlink() and
                not path.resolve().is_relative_to(snapshot.public) and
                not path.resolve().is_relative_to(snapshot.private))
