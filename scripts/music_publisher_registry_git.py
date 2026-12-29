"""Read musical admission state exclusively from a pinned Publisher Git tree.

Trust is anchored in a fresh authenticated checkout of origin/main by the
privileged Publisher. Git object IDs provide integrity, not a second signature
or protection against a compromised main writer. No collector input, local
working-tree file, arbitrary path or proposal-supplied commit is authoritative.
This helper only prepares a state envelope; it does not commit or push.
"""
import json
import re
import subprocess

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_admission_registry as registry

STATE_PATH = "automation/music/publisher-admissions.json"
CATALOGUE_PATH = "docs/grossesondes/concerts.json"
FESTIVALS_PATH = "docs/grossesondes/festivals.json"
FESTIVAL_HISTORY_PATH = "docs/grossesondes/festival-history.json"
MUSIC_HISTORY_PATH = "reviews/grossesondes-music-historical-editions.json"
LICENSED_HELLFEST_PATH = "reviews/grossesondes-music-hellfest-2006-2009-cc-by-sa.json"
LICENSED_HELLFEST_2010S_PATH = "reviews/grossesondes-music-hellfest-2010-2019-cc-by-sa.json"
LICENSED_HELLFEST_2020S_PATH = "reviews/grossesondes-music-hellfest-2022-2026-cc-by-sa.json"
LICENSED_MOTOCULTOR_PATH = "reviews/grossesondes-music-motocultor-2023-2025-cc-by-sa.json"
LICENSED_MOTOCULTOR_ANNUAL_PATH = "reviews/grossesondes-music-motocultor-2010-2019-2022-cc-by-sa.json"
WACKEN_HISTORICAL_RESEARCH_PATH = "reviews/grossesondes-music-wacken-1990-2019-cc-by-sa.json"
WACKEN_RECENT_HISTORICAL_RESEARCH_PATH = "reviews/grossesondes-music-wacken-2022-2026-cc-by-sa.json"
GRASPOP_HISTORICAL_RESEARCH_PATH = "reviews/grossesondes-music-graspop-1996-2025-cc-by-sa.json"
SUMMER_BREEZE_HISTORICAL_RESEARCH_PATH = "reviews/grossesondes-music-summer-breeze-1997-2026-cc-by-sa.json"
BRUTAL_ASSAULT_HISTORICAL_RESEARCH_PATH = "reviews/grossesondes-music-brutal-assault-1996-2025-cc-by-sa.json"
MARYLAND_DEATHFEST_HISTORICAL_RESEARCH_PATH = "reviews/grossesondes-music-maryland-deathfest-2003-2026-cc-by-sa.json"
OBSCENE_EXTREME_HISTORICAL_RESEARCH_PATH = "reviews/grossesondes-music-obscene-extreme-1999-2026-research.json"
PARTY_SAN_HISTORICAL_RESEARCH_PATH = "reviews/grossesondes-music-party-san-1998-2026-research.json"
FESTIVAL_ARTIST_EVIDENCE_PATH = "reviews/grossesondes-music-festival-artist-evidence.json"
MANUAL_EDITORIAL_ADMISSIONS_PATH = "reviews/grossesondes-music-manual-editorial-admissions.json"
MANUAL_EDITORIAL_PROFILES_PATH = "reviews/grossesondes-music-manual-editorial-profiles.json"
SCHEMA = "grossesondes.music.publisher-admission-storage.v1"
MAX_BYTES = 64_000_000
SHA = re.compile(r"[0-9a-f]{40}")


def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            check=False, timeout=30)
    scope.require(result.returncode == 0)
    return result.stdout


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        scope.require(key not in result)
        result[key] = value
    return result


def decode(data):
    scope.require(len(data) <= MAX_BYTES)
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique_object)


def encode(value):
    payload = (json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
    scope.require(len(payload) <= MAX_BYTES)
    return payload


def pinned_main(repo, expected):
    scope.require(isinstance(expected, str) and SHA.fullmatch(expected))
    # Call only after a trusted fresh fetch/checkout under publication lock.
    # Require both refs to agree; a local uncommitted file is never read.
    for ref in ("HEAD", "refs/remotes/origin/main"):
        scope.require(git(repo, "rev-parse", "--verify", ref).decode().strip() == expected)
    scope.require(git(repo, "rev-parse", "--is-shallow-repository").strip() == b"false")
    return expected


def blob_at(repo, commit, path):
    scope.require(SHA.fullmatch(commit) and path in (STATE_PATH, CATALOGUE_PATH, FESTIVALS_PATH, FESTIVAL_HISTORY_PATH, MUSIC_HISTORY_PATH, LICENSED_HELLFEST_PATH, LICENSED_HELLFEST_2010S_PATH, LICENSED_HELLFEST_2020S_PATH, LICENSED_MOTOCULTOR_PATH, LICENSED_MOTOCULTOR_ANNUAL_PATH, WACKEN_HISTORICAL_RESEARCH_PATH, WACKEN_RECENT_HISTORICAL_RESEARCH_PATH, GRASPOP_HISTORICAL_RESEARCH_PATH, SUMMER_BREEZE_HISTORICAL_RESEARCH_PATH, BRUTAL_ASSAULT_HISTORICAL_RESEARCH_PATH, MARYLAND_DEATHFEST_HISTORICAL_RESEARCH_PATH, OBSCENE_EXTREME_HISTORICAL_RESEARCH_PATH, PARTY_SAN_HISTORICAL_RESEARCH_PATH, MANUAL_EDITORIAL_PROFILES_PATH, MANUAL_EDITORIAL_ADMISSIONS_PATH, FESTIVAL_ARTIST_EVIDENCE_PATH))
    row = git(repo, "ls-tree", "-z", commit, "--", path)
    if not row:
        return None
    # Reject symlinks, submodules, directories and ambiguous tree records.
    scope.require(row.endswith(b"\x00") and row.count(b"\x00") == 1)
    meta, name = row[:-1].split(b"\t", 1)
    mode, kind, oid = meta.decode("ascii").split()
    scope.require(mode == "100644" and kind == "blob" and name.decode() == path
                  and SHA.fullmatch(oid))
    return oid


def read_blob(repo, oid):
    scope.require(isinstance(oid, str) and SHA.fullmatch(oid))
    size = int(git(repo, "cat-file", "-s", oid))
    scope.require(0 < size <= MAX_BYTES)
    raw = git(repo, "cat-file", "blob", oid)
    scope.require(len(raw) == size)
    return decode(raw)


def catalogue_history(repo, base, observed=None):
    """Enumerate first-parent changes in publication order, never PR history."""
    if observed is not None:
        # An ancestor reachable only through a merged side branch is not an
        # observed main publication. Require membership in first-parent history.
        chain = git(repo, "rev-list", "--first-parent", base).decode().splitlines()
        scope.require(observed in chain)
    revision = base if observed is None else observed + ".." + base
    changes = git(repo, "log", "--first-parent", "--full-history", "--reverse",
                  "--format=%H", revision, "--", CATALOGUE_PATH).decode().splitlines()
    scope.require(all(SHA.fullmatch(x) for x in changes)
                  and len(changes) == len(set(changes)))
    return changes


def replay(repo, prior, commits, *, genre_attested):
    """Apply every committed catalogue transition, including intermediate corrections.

    Missing or malformed snapshots fail closed; skipping one could revive an
    admission whose only revocation appeared in that revision.
    """
    for commit in commits:
        oid = blob_at(repo, commit, CATALOGUE_PATH)
        scope.require(oid is not None)
        catalogue = read_blob(repo, oid)
        prior = registry.advance(prior, catalogue, genre_attested=genre_attested)
    return prior


def prepare(repo, expected_main, *, genre_attested, allow_bootstrap=False):
    """Build deterministic state from committed public data, never proposals.

    A missing state requires explicit initial authorization. If a prior state
    was deleted on main, bootstrap is refused even with that authorization.
    The returned envelope is not yet a committed or authenticated state.
    """
    base = pinned_main(repo, expected_main)
    cat_oid = blob_at(repo, base, CATALOGUE_PATH)
    scope.require(cat_oid is not None)
    state_oid = blob_at(repo, base, STATE_PATH)
    if state_oid is None:
        scope.require(allow_bootstrap is True)
        history = git(repo, "log", "--first-parent", "-1", "--format=%H",
                      base, "--", STATE_PATH)
        scope.require(not history.strip())
        prior = registry.empty()
        observed = None
    else:
        stored = read_blob(repo, state_oid)
        scope.require(isinstance(stored, dict) and stored.get("schema") == SCHEMA
                      and stored.get("eventPublicationAllowed") is False)
        observed = stored.get("sourceCommit")
        observed_blob = stored.get("sourceCatalogueBlob")
        scope.require(isinstance(observed, str) and SHA.fullmatch(observed)
                      and isinstance(observed_blob, str) and SHA.fullmatch(observed_blob))
        git(repo, "merge-base", "--is-ancestor", observed, base)
        scope.require(blob_at(repo, observed, CATALOGUE_PATH) == observed_blob)
        prior = stored.get("registry")
        registry.unpack(prior)
        # Bind to the previously observed committed catalogue; no private
        # report or worktree mutation may substitute an alleged source.
    changes = catalogue_history(repo, base, observed)
    if state_oid is not None and not changes:
        scope.require(observed_blob == cat_oid)
        return stored
    scope.require(bool(changes))
    # Verify the enumerated history ends at the currently committed content.
    scope.require(blob_at(repo, changes[-1], CATALOGUE_PATH) == cat_oid)
    updated = replay(repo, prior, changes, genre_attested=genre_attested)
    return {"schema": SCHEMA, "sourceCommit": base,
            "sourceCatalogueBlob": cat_oid, "registry": updated,
            "eventPublicationAllowed": False}
