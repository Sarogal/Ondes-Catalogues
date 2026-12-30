"""Bounded offline region proposals for clean, high-contrast posters."""
import io
import warnings
from scripts import music_logo_raster_fingerprint as logo


def _runs(values):
    start = None
    for i, active in enumerate([*values, False]):
        if active and start is None:
            start = i
        elif not active and start is not None:
            yield start, i
            start = None


def propose(mime, body):
    """Return at most 24 padded regions in EXIF-corrected coordinates."""
    from PIL import Image, ImageOps, ImageChops
    logo._require(mime in logo.FORMATS and isinstance(body, bytes)
                  and 0 < len(body) <= logo.MAX_BYTES)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(body)) as im:
                logo._require(im.format == logo.FORMATS[mime]
                              and min(im.size) >= 8 and max(im.size) <= logo.MAX_SIDE
                              and im.width * im.height <= logo.MAX_PIXELS
                              and getattr(im, "n_frames", 1) == 1)
                im.verify()
            with Image.open(io.BytesIO(body)) as im:
                gray = ImageOps.exif_transpose(im).convert("L")
    except (OSError, SyntaxError, Image.DecompressionBombWarning, Image.DecompressionBombError):
        raise ValueError("Invalid poster") from None
    border = sorted(logo._border(gray))
    if border[-1] - border[0] > 24:
        return []
    w, h = gray.size
    mask = ImageChops.difference(gray, Image.new("L", gray.size, border[len(border)//2]))
    mask = mask.point(lambda p: 255 if p >= 48 else 0)
    # Row projection, then column projection within each separated row.
    rows = mask.resize((1, h), Image.Resampling.BOX)
    boxes = []
    for y0, y1 in _runs([v > 0 for v in rows.getdata()]):
        if y1 - y0 < 8:
            continue
        band = mask.crop((0, y0, w, y1))
        cols = band.resize((w, 1), Image.Resampling.BOX)
        spans = list(_runs([v > 0 for v in cols.getdata()]))
        merged = []
        for x0, x1 in spans:
            if merged and x0 - merged[-1][1] <= max(4, (y1-y0)//3):
                merged[-1][1] = x1
            else:
                merged.append([x0, x1])
        for x0, x1 in merged:
            if x1-x0 < 8:
                continue
            pad = max(2, (y1-y0)//10)
            boxes.append([max(0,x0-pad), max(0,y0-pad), min(w,x1+pad), min(h,y1+pad)])
    return boxes if len(boxes) <= 24 else []


def review(mime, body, references, *, private_use_authorized):
    logo._require(private_use_authorized is True and isinstance(references, list)
                  and len(references) <= 5000)
    boxes = propose(mime, body)
    if not boxes:
        return {"regions": [], "status": "no_regions", "reviewOnly": True,
                "artistIdentityVerified": False, "publicationAllowed": False,
                "eventPublicationAllowed": False}
    return logo.review_poster(mime, body, boxes, references,
                              private_use_authorized=True)
