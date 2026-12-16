"""Scoped SVG acquisition: reuse current first-party and Commons provenance."""
from pathlib import Path
import sys

import music_visual_asset_intake as intake
import music_visual_commons_raster as commons
import music_visual_library_view as view


def acquire(encyclopedia, official, batch, admissions, *, today, reference,
            private_use_authorized, names=None, fetch=None):
    if private_use_authorized is not True:
        raise ValueError("Private SVG use not authorized")
    active = view.build(encyclopedia, official, batch, admissions,
                        today=today, names=names)
    if reference not in active["inventory"]["references"]:
        raise ValueError("Inactive SVG reference")
    if reference["sourceKind"] == "wikimedia_commons":
        site, url = commons.UPLOAD, commons.original_url(reference, svg=True)
    elif (reference["artistSource"], reference["sourceKind"]) == ("concert", "artist_official"):
        site, url = reference["sourcePage"], reference["imageUrl"]
    else:
        raise ValueError("Unsupported SVG source")
    root = Path(__file__).resolve().parents[2]
    festival = str(root / "festival-automation")
    if festival not in sys.path:
        sys.path.insert(0, festival)
    from scripts import grossesondes_official_poster_ocr as transport
    if not transport.qualified_svg_url(site, url):
        raise ValueError("Unqualified SVG URL")
    mime, body = (fetch or transport.fetch_svg_logo)(site, url)
    if mime != intake.SVG_MIME:
        raise ValueError("Incorrect SVG MIME type")
    record = intake.bind(encyclopedia, official, batch, admissions,
                         today=today, reference=reference,
                         actual_url=reference["imageUrl"], mime=mime, body=body,
                         private_use_authorized=True, names=names)
    return record, body
