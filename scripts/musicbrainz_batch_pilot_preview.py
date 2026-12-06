"""Read-only rehearsal of a private batch, with aggregate output only.

No archive download, no external artist API, no reservation, no admission.
The snapshot digest is a hint, NOT a freshly authenticated archive. The
single-source register must be loaded from the pinned private commit.
A successful rehearsal never authorizes a real batch.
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
from scripts import music_publisher_registry_git as git_store
from scripts import music_international_publisher_pilot as publisher
from scripts import music_pilot_memory_bootstrap as memories
from scripts import musicbrainz_match_storage as match
from scripts import musicbrainz_genre_screen_snapshot as snapshot
from scripts import musicbrainz_batch_pilot_storage as storage
from scripts import music_wikidata_shared_gate_storage as shared
from scripts import music_wikidata_hold_audit as audit


def discovery_held(checkpoint, *, now):
    """Observe the private discovery cooldown, never claim a shared lock.

    Missing or malformed metadata refuses the preview rather than guessing
    that another consumer has no service hold.
    """
    scope.require(isinstance(checkpoint, dict)
                  and "notBefore" in checkpoint and "lastAttempt" in checkpoint)
    current = dt.datetime.fromtimestamp(now, dt.timezone.utc)
    def parse(value):
        if value is None:
            return None
        scope.require(isinstance(value, str))
        parsed = dt.datetime.fromisoformat(value)
        scope.require(parsed.tzinfo is not None)
        return parsed
    attempted = parse(checkpoint["lastAttempt"])
    until = parse(checkpoint["notBefore"])
    scope.require(attempted is None or attempted <= current)
    scope.require(attempted is None or until is not None and until >= attempted)
    return until is not None and current < until


def run(public_repo, public_base, private_repo, private_base, *, now):
    public_repo, private_repo = Path(public_repo).resolve(), Path(private_repo).resolve()
    scope.require(public_repo != private_repo)
    scope.require(git_store.git(public_repo, "remote", "get-url", "origin").decode().strip()
                  in ("https://github.com/Sarogal/Ondes-Catalogues",
                      "https://github.com/Sarogal/Ondes-Catalogues.git"))
    reciprocal = publisher.load(public_repo, public_base)
    match.check_checkout(private_repo, private_base)
    raw = match.committed_bytes(private_repo, private_base, match.GENRE_TARGET)
    scope.require(raw is not None)
    memory = git_store.decode(raw)
    snapshot.validate(memory)
    checkpoint_raw = match.committed_bytes(private_repo, private_base, match.SOURCE)
    scope.require(checkpoint_raw is not None)
    checkpoint = git_store.decode(checkpoint_raw)
    held = discovery_held(checkpoint, now=now)
    names_raw = match.committed_bytes(private_repo, private_base, match.NAME_RESEARCH)
    scope.require(names_raw is not None)
    envelope, batch_raw = storage.load(private_repo, private_base, allow_bootstrap=True)
    gate_state, gate_raw = shared.load(private_repo, private_base, allow_bootstrap=True)
    assessment = audit.assess(checkpoint, git_store.decode(names_raw), reciprocal,
                              envelope["pilot"] if batch_raw is not None else None,
                              gate_state if gate_raw is not None else None, now=now)
    blockers = assessment["blockers"]
    # Missing new states are expected during rehearsal. Do not mask the
    # hypothetical selection count, but never confuse it with authorization.
    active_hold = any(b.endswith(("_cooldown", "_reservation", "_legacy_hold"))
                      for b in blockers)
    # This additional observation is not a two-way service budget or a lock.
    # During a discovery cooldown, report no eligible request.
    single_state, single_raw = memories.single_load(private_repo, private_base)
    scope.require(single_raw is not None)
    report = storage.reserve(private_repo, private_base, reciprocal, single_state,
                             now=now, expected_sha=memory["report"]["sourceSha256"],
                             preview=True, allow_bootstrap=True)
    if (held or active_hold) and report["status"] == "reserved":
        report = {"status": "not_due", "reservedCount": 0}
    match.check_checkout(private_repo, private_base)
    git_store.pinned_main(public_repo, public_base)
    status = report["status"]
    count = report["reservedCount"]
    scope.require(status in ("reserved", "recovered", "not_due", "previous_reservation_held")
                  and type(count) is int and 0 <= count <= MAX_BATCH_IDS)
    return {"status": "would_" + status, "candidateCount": count,
            "screenedCandidates": len(memory["report"]["privateCandidates"]),
            "discoveryCooldownActive": held,
            "networkHoldBlockers": blockers,
            "nextKnownAllowedAt": assessment["nextKnownAllowedAt"],
            "legacyNameHoldUnresolved": assessment["legacyNameHoldUnresolved"],
            "singleSourceRegistryLoaded": True,
            "archiveAuthenticated": False, "reservationWritten": False,
            "networkQualificationAllowed": False, "eventPublicationAllowed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-repo", required=True, type=Path)
    parser.add_argument("--public-base", required=True)
    parser.add_argument("--private-repo", required=True, type=Path)
    parser.add_argument("--private-base", required=True)
    args = parser.parse_args()
    try:
        report = run(args.public_repo, args.public_base, args.private_repo,
                     args.private_base, now=int(time.time()))
    except (OSError, ValueError, TypeError, KeyError, RuntimeError,
            subprocess.SubprocessError, RecursionError):
        raise SystemExit("Private batch preview refused; no state written") from None
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
