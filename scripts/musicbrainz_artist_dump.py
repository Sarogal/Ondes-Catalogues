"""Stream the official MusicBrainz artist JSONL archive (identity only).

The archive is never extracted to disk. Select explicitly requested public
MBIDs, retain only CC0 identity fields and Wikidata links, and reject
conflicting or duplicated identities. No genre tags, ratings, annotations,
private records or authority to publish events are emitted.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import tarfile
import tempfile
import os
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract

SCHEMA = "grossesondes.music.musicbrainz-dump-identities.v1"
MEMBERS = {"mbdump/artist", "artist/mbdump/artist", "./mbdump/artist", "./artist/mbdump/artist"}
MAX_TARGETS = 10000
MAX_LINE = 64 * 1024 * 1024
MAX_COMPRESSED = 5 * 1024**3
MAX_ARTIST_BYTES = 100 * 1024**3
MAX_ROWS = 10_000_000
LINK = re.compile(r"https?://www\.wikidata\.org/wiki/(Q[1-9][0-9]{0,15})")
SHA = re.compile(r"[a-f0-9]{64}")
SIGNING_FINGERPRINT = "D5E63B4BDCCE195642948684B8FC2375C777580F"


def unique(pairs):
    result = {}
    for key, value in pairs:
        scope.require(key not in result)
        result[key] = value
    return result


def digest(path):
    scope.require(path.is_file() and 0 < path.stat().st_size <= MAX_COMPRESSED)
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(4 * 1024**2), b""):
            h.update(chunk)
    return h.hexdigest()


def identity(row):
    """Minimal allowlist projection. Ignore all supplementary metadata."""
    scope.require(isinstance(row, dict) and contract.mbid(row.get("id")))
    if row.get("type") not in ("Group", "Person") or not scope.exact(row.get("name")):
        return None
    relations = row.get("relations", [])
    scope.require(isinstance(relations, list))
    linked = set()
    for rel in relations:
        scope.require(isinstance(rel, dict))
        if rel.get("type") != "wikidata" or rel.get("ended") is True:
            continue
        url = rel.get("url")
        target = url.get("resource") if isinstance(url, dict) else None
        match = LINK.fullmatch(target) if isinstance(target, str) else None
        if rel.get("target-type") != "url" or match is None:
            return None
        linked.add(match.group(1))
    if len(linked) != 1:
        return None
    return {"musicbrainzId": row["id"], "name": row["name"],
            "artistType": row["type"], "wikidataId": next(iter(linked))}


def scan(path, targets, expected_sha, *, observe=None):
    # Optional internal observer sees selected rows only. Its result is never
    # included in this identity report. Consumers must intersect final identities
    # after duplicate/conflict removal and must not emit raw observations.
    scope.require(observe is None or callable(observe))
    scope.require(isinstance(targets, (set, frozenset)) and 1 <= len(targets) <= MAX_TARGETS
                  and all(contract.mbid(m) for m in targets)
                  and isinstance(expected_sha, str) and SHA.fullmatch(expected_sha))
    scope.require(digest(path) == expected_sha)
    found, seen, conflicts = {}, set(), set()
    rows, members = 0, 0
    scan_start = time.monotonic()
    final_record_without_newline = False
    with tarfile.open(path, "r|xz") as archive:
        for member in archive:
            if member.name not in MEMBERS:
                # Do not extract or execute any member, including metadata.
                continue
            members += 1
            scope.require(members == 1 and member.isfile()
                          and 0 < member.size <= MAX_ARTIST_BYTES)
            handle = archive.extractfile(member)
            scope.require(handle is not None)
            consumed = 0
            with handle:
                while True:
                    line = handle.readline(MAX_LINE + 1)
                    if not line:
                        break
                    rows += 1
                    consumed += len(line)
                    if rows > MAX_ROWS:
                        raise ValueError(f"Artist row budget exceeded at row {rows}")
                    if len(line) > MAX_LINE:
                        raise ValueError(f"Artist record exceeds byte limit at row {rows}")
                    if consumed > member.size:
                        raise ValueError("Artist member exceeds declared size")
                    if not line.endswith(b"\n"):
                        # JSONL permits a complete final JSON value without LF.
                        # Only accept it at the exact end of the signed tar
                        # member. Never accept a truncated or partial record.
                        if consumed != member.size:
                            raise ValueError(f"Non-final record without LF at row {rows}")
                        final_record_without_newline = True
                    try:
                        row = json.loads(line, object_pairs_hook=unique)
                    except (ValueError, UnicodeError, RecursionError):
                        raise ValueError(f"Invalid artist JSON at row {rows}") from None
                    if not isinstance(row, dict) or not contract.mbid(row.get("id")):
                        raise ValueError(f"Invalid artist identity at row {rows}")
                    if rows % 250000 == 0:
                        print(f"Artist scan: {rows} rows, {consumed} bytes", file=sys.stderr,
                              flush=True)
                    mid = row["id"]
                    if mid not in targets:
                        continue
                    if mid in seen:
                        conflicts.add(mid)
                        found.pop(mid, None)
                        continue
                    seen.add(mid)
                    if observe is not None:
                        observe(row)
                    record = identity(row)
                    if record is not None:
                        found[mid] = record
            if consumed != member.size:
                raise ValueError("Incomplete artist member")
    scope.require(members == 1 and rows > 0)
    # One QID must not identify different selected MusicBrainz artists.
    owners = {}
    for mid, row in found.items():
        owners.setdefault(row["wikidataId"], []).append(mid)
    for mids in owners.values():
        if len(mids) != 1:
            conflicts.update(mids)
    for mid in conflicts:
        found.pop(mid, None)
    return {"schema": SCHEMA, "sourceSha256": expected_sha,
            "rowsScanned": rows, "targetsRequested": len(targets),
            "artistMemberBytes": consumed, "scanSeconds": round(time.monotonic() - scan_start, 2),
            "finalRecordWithoutNewline": final_record_without_newline,
            "targetsFound": len(seen), "conflictingTargets": len(conflicts),
            "identities": [found[m] for m in sorted(found)],
            "source": "MusicBrainz artist JSON dump", "license": "CC0-1.0",
            "identityAuthenticated": False, "genreAuthenticated": False,
            "eventPublicationAllowed": False}


def signed_manifest_digest(manifest, status):
    """Check GnuPG machine status after successful detached verification.

    The caller must run GnuPG itself, check exit status and use a temporary
    keyring. This parser is not an independent cryptographic verifier.
    """
    scope.require(isinstance(manifest, str) and len(manifest) <= 100000
                  and isinstance(status, str) and len(status) <= 100000)
    signatures = []
    bad = {"BADSIG", "ERRSIG", "EXPSIG", "EXPKEYSIG", "REVKEYSIG",
           "NO_PUBKEY", "KEYEXPIRED", "SIGEXPIRED", "KEYREVOKED", "FAILURE"}
    for line in status.splitlines():
        if not line.startswith("[GNUPG:] "):
            continue
        fields = line.split()
        scope.require(len(fields) >= 2 and fields[1] not in bad)
        if fields[1] == "VALIDSIG":
            # Fingerprint of the signing key followed by signature fields and,
            # when present, the primary-key fingerprint. Pin either the actual
            # primary key or a signing subkey bound to the pinned primary.
            scope.require(len(fields) in (11, 12))
            primary = fields[11] if len(fields) == 12 else fields[2]
            scope.require(primary == SIGNING_FINGERPRINT)
            signatures.append(fields[2])
    scope.require(len(signatures) == 1)
    digests = [m.group(1) for line in manifest.splitlines()
               if (m := re.fullmatch(r"([a-f0-9]{64})\s+\*?artist\.tar\.xz", line))]
    scope.require(len(digests) == 1)
    return digests[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    manifest = sub.add_parser("manifest")
    manifest.add_argument("--manifest", type=Path, required=True)
    manifest.add_argument("--signature-status", type=Path, required=True)
    scanner = sub.add_parser("scan")
    scanner.add_argument("--archive", required=True, type=Path)
    scanner.add_argument("--sha256", required=True)
    scanner.add_argument("--mbid", action="append", required=True)
    scanner.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.command == "manifest":
        scope.require(args.manifest.stat().st_size <= 100000
                      and args.signature_status.stat().st_size <= 100000)
        print(signed_manifest_digest(args.manifest.read_text(encoding="utf-8"),
                                    args.signature_status.read_text(encoding="utf-8")))
        return
    report = scan(args.archive, set(args.mbid), args.sha256)
    # Never leave a partial report if a scan or archive validation fails.
    scope.require(not args.output.exists())
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=args.output.parent,
                                     delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump(report, handle, ensure_ascii=False, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(temp, args.output)
        finally:
            temp.unlink(missing_ok=True)
    print(json.dumps({k: v for k, v in report.items() if k != "identities"},
                     sort_keys=True))


if __name__ == "__main__":
    main()
