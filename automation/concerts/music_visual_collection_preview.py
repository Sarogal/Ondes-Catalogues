"""Plan one bounded graphical collection from current committed inputs.

Read-only: no directory calls, download, reservation, commit or publication.
Counts distinguish references, stored original integrity and pending sources.
The next execution adapter must independently authorize private processing,
persist a reservation and observe source cooldowns before any actual download.
"""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

import music_visual_library_view as view
import music_visual_asset_storage as storage
import music_visual_commons_raster as commons
from scripts import musicbrainz_match_storage as match
from scripts import musicbrainz_batch_pilot_storage as batch_store
from scripts import music_international_publisher_pilot as publisher
from scripts import music_publisher_registry_git as git_store

OFFICIAL = "automation/concerts/intake/artist-genre-evidence.json"
PUBLIC_ORIGINS = {"https://github.com/Sarogal/Ondes-Catalogues",
                  "https://github.com/Sarogal/Ondes-Catalogues.git"}
MAX_REFERENCES = 50000


def route(reference):
    root = Path(__file__).resolve().parents[2]
    festival = str(root / "festival-automation")
    if festival not in sys.path:
        sys.path.insert(0, festival)
    from scripts import grossesondes_official_poster_ocr as transport
    is_svg = urlsplit(reference["imageUrl"]).path.lower().endswith(".svg")
    qualify = transport.qualified_svg_url if is_svg else transport.qualified_url
    try:
        if reference["sourceKind"] == "wikimedia_commons":
            site, url = commons.UPLOAD, commons.original_url(reference, svg=is_svg)
        elif (reference["artistSource"], reference["sourceKind"]) == ("concert", "artist_official"):
            site, url = reference["sourcePage"], reference["imageUrl"]
        else:
            return None
        if not qualify(site, url):
            return None
        return {"sourceKind": reference["sourceKind"],
                "format": "svg" if is_svg else "raster",
                "origin": urlsplit(url).hostname}
    except (ValueError, KeyError, TypeError, UnicodeError):
        return None


def plan(encyclopedia, official, batch, admissions, *, today, read_asset,
         names=None, private_use_authorized=False, due=None):
    """Choose one missing supported reference, never use an image as proof."""
    if type(private_use_authorized) is not bool or not callable(read_asset) or (due is not None and not callable(due)):
        raise ValueError("Invalid visual collection plan")
    library = view.build(encyclopedia, official, batch, admissions,
                         today=today, names=names)
    rows = library["inventory"]["references"]
    if len(rows) > MAX_REFERENCES:
        raise ValueError("Visual inventory exceeds planning budget")
    by_path = {}
    for row in rows:
        by_path.setdefault(storage.asset_path(row), []).append(row)
    artists_with_files, stored, missing, candidates = set(), 0, 0, []
    unsupported = restricted = conflicts = invalid = denied = cooling = 0
    for path, observations in sorted(by_path.items()):
        # Stable path groups several observations of the same original.
        # Any explicit restriction or inconsistent known digest wins.
        if any(r["rightsStatus"] == "restricted" for r in observations):
            restricted += 1
            continue
        hashes = {r["sha256"] for r in observations if r["sha256"]}
        if len(hashes) > 1:
            conflicts += 1
            continue
        ref = max(observations, key=lambda r: (r["sha256"] is not None,
                  r["rightsStatus"] in ("license_documented","permission_documented"),
                  r["observedAt"]))
        existing = read_asset(path)
        if existing is not None:
            try:
                record, body = storage._decode(existing)
                if (storage.asset_path(record["reference"]) != path
                        or hashes and hashlib.sha256(body).hexdigest() not in hashes):
                    raise ValueError("Asset digest conflict")
            except (ValueError, KeyError, TypeError, UnicodeError, RecursionError):
                invalid += 1
                continue
            stored += 1
            artists_with_files.add((ref["artistSource"], ref["artistReference"]))
            continue
        missing += 1
        method = route(ref)
        if method is None:
            unsupported += 1
            continue
        if not private_use_authorized:
            denied += 1
            continue
        if due is not None and not due(ref, method):
            cooling += 1
            continue
        candidates.append((ref, method))
    # Prefer a first visual reference for an artist, then oldest observation.
    # No special names, IDs, origin-specific exception or download quota here.
    candidates.sort(key=lambda pair: ((pair[0]["artistSource"], pair[0]["artistReference"])
                    in artists_with_files, pair[0]["observedAt"],
                    storage.asset_path(pair[0])))
    selected = None if not candidates else {
        "reference": candidates[0][0], "route": candidates[0][1]}
    return {"schema": "grossesondes.music.visual-collection-preview.v1",
            "asOf": today.isoformat(),
            "eligibleArtistReferences": library["counts"]["eligibleArtistReferences"],
            "observations": len(rows), "distinctReferences": len(by_path),
            "storedOriginalsIntegrityChecked": stored,
            "artistsWithStoredOriginals": len(artists_with_files),
            "missingReferences": missing, "unsupportedReferences": unsupported,
            "restrictedReferences": restricted, "conflictingReferences": conflicts,
            "invalidStoredReferences": invalid, "authorizationRequired": denied,
            "readyReferences": len(candidates), "cooldownReferences": cooling, "selected": selected,
            "networkAllowed": False, "publicationAllowed": False,
            "eventPublicationAllowed": False}


def committed_inputs(public_repo, public_base, private_repo, private_base):
    public, private = Path(public_repo).resolve(), Path(private_repo).resolve()
    if (public == private or git_store.git(public,"remote","get-url","origin")
            .decode().strip() not in PUBLIC_ORIGINS):
        raise ValueError("Wrong Publisher checkout")
    match.check_checkout(private, private_base)
    admissions = publisher.load(public, public_base)
    def read(path):
        raw = match.committed_bytes(private, private_base, path)
        if raw is None:
            raise ValueError("Missing visual input")
        return git_store.decode(raw)
    encyclopedia = read(match.ENCYCLOPEDIA)
    names = read(match.NAME_RESEARCH)
    raw = storage._committed(private, private_base, OFFICIAL)
    official = None if raw is None else git_store.decode(raw)
    batch, _ = batch_store.load(private, private_base)
    match.check_checkout(private, private_base)
    git_store.pinned_main(public, public_base)
    return (encyclopedia, official, batch, admissions), names


def committed_preview(public_repo, public_base, private_repo, private_base, *, today,
                      private_use_authorized=False):
    inputs, names = committed_inputs(public_repo, public_base, private_repo, private_base)
    return plan(*inputs, today=today, names=names,
                private_use_authorized=private_use_authorized,
                read_asset=lambda path: storage._committed(
                    Path(private_repo).resolve(), private_base, path))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public", required=True)
    parser.add_argument("--public-base", required=True)
    parser.add_argument("--private", required=True)
    parser.add_argument("--private-base", required=True)
    parser.add_argument("--today", required=True, type=dt.date.fromisoformat)
    args = parser.parse_args()
    # CLI exposes only aggregate counts, never private references or bytes.
    report = committed_preview(args.public, args.public_base, args.private,
                               args.private_base, today=args.today)
    del report["selected"]
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
