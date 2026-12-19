"""Local shape fingerprints for isolated, clean band logos or poster crops.

No I/O other than decoding caller-supplied bytes. The caller must establish
scope, provenance and lawful use before providing them. This is a geometric
similarity signal, not artist authentication, OCR or an event approval.
Illustrated backgrounds, SVG and ambiguous masks are deliberately not
interpreted by this first raster profile.
"""
import hashlib
import io
import re
import warnings

PROFILE = "go-logo-shape64-v1"
SIDE = 64
INNER = 60
MAX_BYTES = 6 * 1024 * 1024
MAX_SIDE = 6000
MAX_PIXELS = 12_000_000
FORMATS = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}
MASK_HEX = re.compile(r"[0-9a-f]{1024}")
SHA = re.compile(r"[0-9a-f]{64}")


def _require(ok):
    if not ok:
        raise ValueError("Invalid or ambiguous logo raster")


def _border(image):
    w, h = image.size
    return (list(image.crop((0, 0, w, 1)).getdata())
            + list(image.crop((0, h-1, w, h)).getdata())
            + list(image.crop((0, 0, 1, h)).getdata())
            + list(image.crop((w-1, 0, w, h)).getdata()))


def _mask(image):
    from PIL import Image, ImageChops
    rgba = image.convert("RGBA")
    alpha = rgba.getchannel("A")
    low, high = alpha.getextrema()
    if low < 16 and high >= 192 and max(_border(alpha)) <= 32:
        # A transparent silhouette is independent of lettering color.
        mask = alpha.point(lambda a: 255 if a >= 128 else 0)
    else:
        _require(low >= 240)
        gray = rgba.convert("L")
        border = sorted(_border(gray))
        # A clean background only: textured poster crops need a later
        # segmentation stage, not a guessed threshold.
        _require(border[-1] - border[0] <= 24)
        background = border[len(border)//2]
        diff = ImageChops.difference(gray, Image.new("L", gray.size, background))
        mask = diff.point(lambda a: 255 if a >= 48 else 0)
    box = mask.getbbox()
    _require(box is not None)
    crop = mask.crop(box)
    w, h = crop.size
    _require(min(w, h) >= 8 and max(w, h) <= 16 * min(w, h))
    fill = crop.histogram()[255] / (w*h)
    _require(0.03 <= fill <= 0.94)
    # Preserve the logo aspect ratio; do not stretch a tall mark into a
    # wordmark. Tight crop makes transparent or plain padding irrelevant.
    size = (max(1, round(w * INNER / max(w,h))),
            max(1, round(h * INNER / max(w,h))))
    small = crop.resize(size, Image.Resampling.LANCZOS).point(lambda a: 255 if a >= 128 else 0)
    canvas = Image.new("L", (SIDE, SIDE))
    canvas.paste(small, ((SIDE-size[0])//2, (SIDE-size[1])//2))
    bits = 0
    for px in canvas.getdata():
        bits = (bits << 1) | int(px != 0)
    _require(16 <= bits.bit_count() <= INNER*INNER)
    return format(bits, "01024x"), round(w/h * 1000)


def fingerprint(mime, body):
    """Fingerprint one static raster; reject unsupported or ambiguous inputs."""
    from PIL import Image, ImageOps
    _require(isinstance(mime, str) and mime in FORMATS
             and isinstance(body, bytes) and 0 < len(body) <= MAX_BYTES)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(body)) as image:
                _require(image.format == FORMATS[mime]
                         and min(image.size) >= 8 and max(image.size) <= MAX_SIDE
                         and image.width*image.height <= MAX_PIXELS
                         and getattr(image, "n_frames", 1) == 1)
                image.verify()
            with Image.open(io.BytesIO(body)) as image:
                mask, aspect = _mask(ImageOps.exif_transpose(image))
    except (OSError, SyntaxError, Image.DecompressionBombWarning, Image.DecompressionBombError):
        raise ValueError("Invalid logo image") from None
    return {"profile": PROFILE, "sha256": hashlib.sha256(body).hexdigest(),
            "mask": mask, "aspectMilli": aspect, "reviewOnly": True}


def _validate(value):
    _require(isinstance(value, dict) and set(value) == {
        "profile", "sha256", "mask", "aspectMilli", "reviewOnly"}
        and value["profile"] == PROFILE and value["reviewOnly"] is True
        and isinstance(value["sha256"], str) and SHA.fullmatch(value["sha256"])
        and isinstance(value["mask"], str) and MASK_HEX.fullmatch(value["mask"])
        and type(value["aspectMilli"]) is int and 62 <= value["aspectMilli"] <= 16000)
    bits = int(value["mask"], 16)
    _require(16 <= bits.bit_count() <= INNER*INNER)
    return bits


def compare(left, right):
    """Return bounded shape overlap, not a thresholded identity decision.

    A high overlap alone can be shared by different bands, especially simple
    symbols. A future ranked search must handle collisions and corroboration.
    """
    a, b = _validate(left), _validate(right)
    overlap = (a & b).bit_count()
    union = (a | b).bit_count()
    return {"sameBytes": left["sha256"] == right["sha256"],
            "shapeOverlapBasisPoints": round(10000 * overlap / union),
            "aspectDifferenceMilli": abs(left["aspectMilli"] - right["aspectMilli"]),
            "reviewOnly": True, "artistIdentityVerified": False,
            "eventPublicationAllowed": False}


def rank_crop(mime, body, references, *, private_use_authorized):
    """Rank one isolated poster region against current eligible logo variants.

    Caller supplies a prevalidated, in-scope review set with explicit recognition
    permission. Records from acquisition alone are ineligible. Scores express
    silhouette overlap, never probability. Return only typed candidate IDs.
    """
    _require(private_use_authorized is True and isinstance(references, list)
             and len(references) <= 5000)
    return _rank(fingerprint(mime, body), references)


def _rank(query, references):
    scores = {}
    for record in references:
        _require(isinstance(record, dict) and record.get("recognitionAllowed") is True
                 and record.get("reviewOnly") is True
                 and record.get("eventPublicationAllowed") is False
                 and record.get("artistIdentityVerified") is False)
        ref = record.get("reference")
        _require(isinstance(ref, dict))
        kind, ident = ref.get("artistSource"), ref.get("artistReference")
        _require(kind in ("international", "concert") and isinstance(ident, str)
                 and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,159}", ident)
                 and (kind != "international" or re.fullmatch(r"Q[1-9][0-9]{0,15}", ident)))
        other = record.get("fingerprint")
        score = compare(query, other)
        if score["aspectDifferenceMilli"] * 10 > max(query["aspectMilli"], other["aspectMilli"]):
            continue
        key = (kind, ident)
        scores[key] = max(scores.get(key, 0), score["shapeOverlapBasisPoints"])
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    # Conservative initial review thresholds, not calibrated for publication.
    status, candidates = "no_match", []
    if ranked and ranked[0][1] >= 8500:
        close = [(key, score) for key, score in ranked if ranked[0][1] - score <= 500]
        status = "ambiguous" if len(close) > 1 else "review_candidate"
        candidates = [{"artistSource": key[0], "artistReference": key[1],
                       "shapeOverlapBasisPoints": score} for key, score in close[:5]]
    return {"status": status, "candidates": candidates, "reviewOnly": True,
            "artistIdentityVerified": False, "eventPublicationAllowed": False,
            "publicationAllowed": False}


def review_poster(mime, body, boxes, references, *, private_use_authorized):
    """Review up to 24 caller-located boxes in EXIF-corrected pixel coordinates."""
    from PIL import Image, ImageOps
    _require(private_use_authorized is True and isinstance(boxes, list)
             and 1 <= len(boxes) <= 24 and isinstance(references, list)
             and len(references) <= 5000 and isinstance(body, bytes)
             and 0 < len(body) <= MAX_BYTES and isinstance(mime, str) and mime in FORMATS)
    results = []
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            with Image.open(io.BytesIO(body)) as image:
                _require(image.format == FORMATS[mime] and max(image.size) <= MAX_SIDE
                         and image.width * image.height <= MAX_PIXELS
                         and getattr(image, "n_frames", 1) == 1)
                image.verify()
            with Image.open(io.BytesIO(body)) as image:
                poster = ImageOps.exif_transpose(image).convert("RGBA")
        except (OSError, SyntaxError, Image.DecompressionBombWarning, Image.DecompressionBombError):
            raise ValueError("Invalid poster image") from None
    budget = MAX_PIXELS
    for box in boxes:
        _require(isinstance(box, (list, tuple)) and len(box) == 4
                 and all(type(v) is int for v in box))
        x, y, right, bottom = box
        _require(0 <= x <= right - 8 and right <= poster.width
                 and 0 <= y <= bottom - 8 and bottom <= poster.height)
        budget -= (right - x) * (bottom - y)
        _require(budget >= 0)
        data = io.BytesIO()
        poster.crop(box).save(data, format="PNG")
        try:
            query = fingerprint("image/png", data.getvalue())
        except ValueError:
            results.append({"box": list(box), "status": "unreadable", "candidates": []})
            continue
        result = _rank(query, references)
        results.append(dict(result, box=list(box)))
    return {"regions": results, "reviewOnly": True, "artistIdentityVerified": False,
            "publicationAllowed": False, "eventPublicationAllowed": False}
