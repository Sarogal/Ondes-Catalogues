"""Bridge current scoped logo references to caller-supplied private raster bytes.

No filesystem writes, rights clearance, or artist/event approval.
Binding is offline; explicit acquisition reuses the bounded first-party transport.
A trusted acquisition controller must establish the actual response URL,
provenance and lawful private processing before supplying any bytes.
"""
from pathlib import Path
import sys

import music_visual_library_view as view
from scripts import music_logo_raster_fingerprint as raster
from scripts import music_logo_svg_render as svg

SVG_MIME = "image/svg+xml"

SCHEMA = "grossesondes.music.private-logo-fingerprint.v1"


def _require(condition):
    if not condition:
        raise ValueError("Invalid private visual asset intake")


def bind(encyclopedia, official, batch, admissions, *, today, reference,
         actual_url, mime, body, private_use_authorized, names=None):
    """Fingerprint a single observed image against freshly rebuilt scope.

    The caller's authorization is a precondition, not a licence determination.
    References not present in the current derived library (including revoked
    artists and removed official sources) cannot bind any image.
    """
    _require(private_use_authorized is True and isinstance(reference, dict))
    current = view.build(encyclopedia, official, batch, admissions,
                         today=today, names=names)
    _require(reference in current["inventory"]["references"]
             and actual_url == reference["imageUrl"])
    extra = {}
    if mime == SVG_MIME:
        # Keep the original SVG digest distinct from the generated PNG.
        rendered, _ = svg.render(body)
        fingerprint = rendered["fingerprint"]
        source_hash = rendered["sourceSha256"]
        extra = {"sourceSha256": source_hash,
                 "rendererProfile": rendered["rendererProfile"]}
    else:
        fingerprint = raster.fingerprint(mime, body)
        source_hash = fingerprint["sha256"]
    _require(reference["sha256"] is None
             or reference["sha256"] == source_hash)
    return {"schema": SCHEMA, "asOf": today.isoformat(),
            "reference": dict(reference), "mime": mime,
            "byteCount": len(body), "fingerprint": fingerprint, **extra,
            "reviewOnly": True, "rightsClearedByIntake": False,
            "artistIdentityVerified": False, "recognitionAllowed": False,
            "publicationAllowed": False, "eventPublicationAllowed": False}


def acquire_official_raster(encyclopedia, official, batch, admissions, *,
                            today, reference, private_use_authorized,
                            names=None, fetch=None):
    """Acquire one current first-party raster with the existing pinned transport.

    The caller owns scheduling, per-origin cooldown, and lawful private use.
    Only exact same-origin official raster URLs are handled in this adapter.
    Commons, SVG and redirects need separate transport support, not a bypass.
    Return the bound record and original bytes to the private caller; no writes.
    """
    _require(private_use_authorized is True and isinstance(reference, dict))
    current = view.build(encyclopedia, official, batch, admissions,
                         today=today, names=names)
    _require(reference in current["inventory"]["references"]
             and reference["artistSource"] == "concert"
             and reference["sourceKind"] == "artist_official")
    # Reuse the audited image transport rather than adding an HTTP client.
    root = Path(__file__).resolve().parents[2]
    festival_path = str(root / "festival-automation")
    if festival_path not in sys.path:
        sys.path.insert(0, festival_path)
    from scripts import grossesondes_official_poster_ocr as transport
    source, url = reference["sourcePage"], reference["imageUrl"]
    _require(transport.qualified_url(source, url))
    # No retry or fallback. Propagate service and validation errors so the
    # caller can record the failure and apply its existing cooldown.
    mime, body = (fetch or transport.fetch_poster)(source, url)
    _require(mime in raster.FORMATS)
    record = bind(encyclopedia, official, batch, admissions, today=today,
                  reference=reference, actual_url=url, mime=mime, body=body,
                  private_use_authorized=private_use_authorized, names=names)
    return record, body
