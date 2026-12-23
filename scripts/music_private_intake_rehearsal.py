"""One bounded, read-only replay of the private-to-Publisher musical lane.

The future workflow must substitute this for the existing OSM review budget,
not run it as an additional collection lane. No ledger, review-memory or
public catalogue writes. No dispatch. A trusted caller supplies two clean,
authenticated and current main checkouts. Reports remain ephemeral/private.
"""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

from automation.concerts import approval_preflight as preflight
from automation.concerts import dynamic_osm_official_proposals as producer
from scripts import musicbrainz_match_storage as match
from scripts import music_publisher_registry_git as storage
from scripts.music_publisher_authenticated_snapshot import Snapshot
from scripts.concert_artist_scope_contract import require

REFERENCE = "docs/grossesondes/concerts-reference.json"
REVIEW = "automation/concerts/intake/single-official-osm-proposals.json"
GENRE_LEADS = "automation/concerts/intake/artist-genre-evidence.json"


def _committed(repo, base, path, *, optional=False):
    """Fixed paths only; read real committed regular blobs, not worktrees."""
    require(path in (REFERENCE, REVIEW, GENRE_LEADS, match.ENCYCLOPEDIA))
    raw = storage.git(repo, "ls-tree", "-z", base, "--", path)
    if not raw and optional:
        return None
    require(raw.endswith(b"\x00") and raw.count(b"\x00") == 1)
    meta, name = raw[:-1].split(b"\t", 1)
    mode, kind, oid = meta.decode("ascii").split()
    require(mode == "100644" and kind == "blob" and name.decode() == path
            and storage.SHA.fullmatch(oid))
    # Preserve the private encyclopedia reader's existing 48 MB ceiling.
    if path == match.ENCYCLOPEDIA:
        require(0 < int(storage.git(repo, "cat-file", "-s", oid))
                <= match.MAX_BYTES)
    return storage.read_blob(repo, oid)


def rehearse(snapshot, today, *, slot, limit, max_seconds, fetch=None):
    """Producer -> exact preflight, with unchanged committed prior memories."""
    require(isinstance(snapshot, Snapshot))
    snapshot.check_heads()
    prior = snapshot.read_approvals()
    public, pb = snapshot.public, snapshot.public_base
    private, vb = snapshot.private, snapshot.private_base
    current = storage.read_blob(public, storage.blob_at(public, pb, storage.CATALOGUE_PATH))
    reference = _committed(public, pb, REFERENCE)
    raw = match.committed_bytes(private, vb, match.INTAKE_REGISTRY)
    require(raw is not None)
    registry = storage.decode(raw)
    memory = _committed(private, vb, REVIEW, optional=True)
    evidence = _committed(private, vb, GENRE_LEADS, optional=True)
    encyclopedia = _committed(private, vb, match.ENCYCLOPEDIA, optional=True)
    candidate, review = producer.build(
        registry, current, prior, today, slot=slot, limit=limit,
        max_seconds=max_seconds, prior=memory, artist_evidence=evidence,
        encyclopedia=encyclopedia, music_snapshot=snapshot,
        **({"fetch": fetch} if fetch is not None else {}))
    # Reuse the exact existing append-only validation and Publisher, including
    # subset replay. No candidate can supply authorization or override inputs.
    stats, _, rejected = preflight.select_authenticated_preview(
        prior, candidate, reference, current, today, music_snapshot=snapshot)
    snapshot.assert_inputs(current, prior)
    return {
        "schema": "grossesondes.music.private-intake-rehearsal.v1",
        "examined": review["examined"],
        "previouslyReviewed": review["previouslyReviewed"],
        "proposed": len(candidate["approvals"]) - len(prior["approvals"]),
        "prevalidated": stats["newApprovals"],
        "rejected": len(rejected),
        "privateApprovalApplied": False,
        "publicationAllowed": False,
        "reviewMemoryPersisted": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-repo", required=True, type=Path)
    parser.add_argument("--private-repo", required=True, type=Path)
    parser.add_argument("--scan-slot", required=True, type=int, choices=(0, 1, 2))
    parser.add_argument("--limit", type=int, default=producer.MAX_CHECKS)
    parser.add_argument("--max-seconds", type=int, default=producer.MAX_REVIEW_SECONDS)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--confirm-read-only", action="store_true", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        public, private = args.public_repo.resolve(), args.private_repo.resolve()
        report = args.report
        require(not report.is_symlink() and not report.exists()
                and not report.resolve().is_relative_to(public)
                and not report.resolve().is_relative_to(private))
        require(report.parent.is_dir())
        pb = storage.git(public, "rev-parse", "HEAD").decode().strip()
        vb = storage.git(private, "rev-parse", "HEAD").decode().strip()
        snapshot = Snapshot(public, pb, private, vb)
        result = rehearse(snapshot, dt.datetime.now(ZoneInfo("Europe/Paris")).date(),
                           slot=args.scan_slot, limit=args.limit, max_seconds=args.max_seconds)
        snapshot.check_heads()
        # Exclusive output; never overwrite a prior receipt or follow a link.
        with report.open("x", encoding="utf-8") as out:
            json.dump(result, out, ensure_ascii=False, indent=2)
            out.write("\n")
    except Exception:
        print("Private musical intake rehearsal refused; no publication.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
