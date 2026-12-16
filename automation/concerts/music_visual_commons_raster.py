"""Resolve only exact Commons raster references to their canonical original.

No generic redirect following, SVG execution, rights clearance or publication.
Caller owns rate limits and authorization for private use. The deterministic
Wikimedia upload path is derived from the exact stored Commons filename.
"""
import hashlib
from pathlib import Path
import sys
from urllib.parse import quote, unquote, urlsplit

import music_visual_asset_intake as intake
import music_visual_library_view as view
from scripts import music_logo_claims

PREFIX = "https://commons.wikimedia.org/wiki/Special:FilePath/"
UPLOAD = "https://upload.wikimedia.org/wikipedia/commons/"


def _require(ok):
    if not ok:
        raise ValueError("Invalid Commons raster reference")


def original_url(reference, *, svg=False):
    _require(isinstance(reference, dict)
             and reference.get("artistSource") == "international"
             and reference.get("sourceKind") == "wikimedia_commons")
    url = reference.get("imageUrl")
    _require(isinstance(url, str) and url.startswith(PREFIX))
    encoded = url[len(PREFIX):]
    filename = unquote(encoded, errors="strict")
    _require(music_logo_claims.valid_filename(filename)
             and filename == filename.replace(" ", "_")
             and quote(filename, safe="") == encoded
             and filename.lower().endswith((".svg",) if svg else
                                           (".png", ".jpg", ".jpeg", ".webp")))
    # Commons normalizes the first letter. Refuse noncanonical first letters
    # rather than silently selecting a differently named asset.
    _require(filename[0] == filename[0].upper())
    digest = hashlib.md5(filename.encode("utf-8"), usedforsecurity=False).hexdigest()
    return UPLOAD + digest[0] + "/" + digest[:2] + "/" + encoded


def acquire(encyclopedia, official, batch, admissions, *, today, reference,
            private_use_authorized, names=None, fetch=None):
    """Fetch one exact original raster, returning bytes and scoped fingerprint.

    The transport must not follow redirects. The canonical URL remains tied
    to the original filename; never trust an arbitrary URL supplied by a page.
    The original Commons reference is retained for storage and provenance.
    """
    _require(private_use_authorized is True)
    active = view.build(encyclopedia, official, batch, admissions,
                        today=today, names=names)
    _require(reference in active["inventory"]["references"])
    direct = original_url(reference)
    if fetch is None:
        root = Path(__file__).resolve().parents[2]
        festival = str(root / "festival-automation")
        if festival not in sys.path:
            sys.path.insert(0, festival)
        from scripts import grossesondes_official_poster_ocr as transport
        # The existing transport refuses encoded paths. This first adapter
        # supports only filenames whose canonical path needs no escaping.
        # Do not relax the generic transport's URL contract.
        _require(transport.qualified_url(UPLOAD, direct))
        fetch = transport.fetch_poster
    mime, body = fetch(UPLOAD, direct)
    _require(mime in intake.raster.FORMATS)
    record = intake.bind(encyclopedia, official, batch, admissions,
                         today=today, reference=reference,
                         actual_url=reference["imageUrl"], mime=mime, body=body,
                         private_use_authorized=private_use_authorized, names=names)
    return record, body
