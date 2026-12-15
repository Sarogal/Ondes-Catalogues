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
