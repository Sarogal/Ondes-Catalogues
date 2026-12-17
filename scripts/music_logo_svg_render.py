"""Bounded offline rasterization of simple, self-contained SVG band logos.

Never load external assets, scripts, CSS, fonts, links, or arbitrary XML.
The original SVG hash and derived PNG hash are distinct provenance fields.
This renderer is not an acquisition, licensing, or recognition decision.
"""
import hashlib
import io
import math
import os
import re
import subprocess
import xml.etree.ElementTree as ET

from scripts import music_logo_raster_fingerprint as raster

NS = "http://www.w3.org/2000/svg"
MAX_BYTES = 256 * 1024
MAX_NODES = 1024
MAX_DEPTH = 24
MAX_NUMBERS = 16000
SIDE = 512
PAD = 8
NUM = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
SHAPES = {"g", "path", "rect", "circle", "ellipse", "line", "polygon", "polyline"}
COMMON = {"fill", "stroke", "fill-rule", "clip-rule", "opacity", "fill-opacity",
          "stroke-opacity", "stroke-width", "stroke-linecap", "stroke-linejoin",
          "stroke-miterlimit", "transform"}
GEOMETRY = {
    "g": set(), "path": {"d"},
    "rect": {"x", "y", "width", "height", "rx", "ry"},
    "circle": {"cx", "cy", "r"}, "ellipse": {"cx", "cy", "rx", "ry"},
    "line": {"x1", "x2", "y1", "y2"},
    "polygon": {"points"}, "polyline": {"points"},
}
COLOR = re.compile(r"(?:#[0-9a-fA-F]{3,8}|[a-zA-Z]{1,24})")
TRANSFORM = re.compile(r"(?:(?:matrix|translate|scale|rotate|skewX|skewY)\s*\([0-9eE+.,\s-]+\)\s*,?\s*)+")


def require(ok):
    if not ok:
        raise ValueError("Unsupported or ambiguous SVG logo")


def numbers(value, budget):
    values = re.findall(NUM, value)
    budget[0] += len(values)
    require(budget[0] <= MAX_NUMBERS)
    out = [float(x) for x in values]
    require(all(math.isfinite(x) and abs(x) <= 100000 for x in out))
    return out


def sanitize(body):
    require(isinstance(body, bytes) and 0 < len(body) <= MAX_BYTES)
    # Strict UTF-8 avoids alternative encodings hiding a declaration.
    raw = body.decode("utf-8-sig")
    require(not re.search(r"<!\s*(?:DOCTYPE|ENTITY)", raw, re.I))
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        raise ValueError("Invalid SVG XML") from None
    require(root.tag == "{" + NS + "}svg")
    budget = [0]
    nodes = 0

    def attribute(key, value):
        require(isinstance(value, str) and len(value) <= MAX_BYTES)
        if key in ("fill", "stroke"):
            require(COLOR.fullmatch(value) and value.lower() != "url")
        elif key in ("fill-rule", "clip-rule"):
            require(value in ("nonzero", "evenodd"))
        elif key == "stroke-linecap":
            require(value in ("butt", "round", "square"))
        elif key == "stroke-linejoin":
            require(value in ("miter", "round", "bevel"))
        elif key == "transform":
            require(TRANSFORM.fullmatch(value) and len(value) <= 512)
            numbers(value, budget)
        elif key == "d":
            require(re.fullmatch(r"[MmZzLlHhVvCcSsQqTtAa0-9eE+.,\s-]+", value))
            require(numbers(value, budget))
        elif key in ("points", "viewBox"):
            require(re.fullmatch(r"[0-9eE+.,\s-]+", value))
            require(numbers(value, budget))
        else:
            require(re.fullmatch(NUM + r"(?:px)?", value))
            require(len(numbers(value, budget)) == 1)

    def visit(node, depth, is_root=False):
        nonlocal nodes
        nodes += 1
        require(nodes <= MAX_NODES and depth <= MAX_DEPTH)
        require(isinstance(node.tag, str) and node.tag.startswith("{" + NS + "}"))
        tag = node.tag.split("}", 1)[1]
        allowed = COMMON | ({"viewBox", "width", "height"} if is_root else GEOMETRY.get(tag, set()))
        require(is_root or tag in SHAPES)
        require(not (node.text or "").strip() and not (node.tail or "").strip())
        clean = ET.Element(tag)
        for key, value in node.attrib.items():
            require(key in allowed)
            attribute(key, value)
            clean.set(key, value)
        for child in node:
            if child.tag in ("{" + NS + "}title", "{" + NS + "}desc"):
                require(not list(child) and not (child.tail or "").strip())
                continue
            require(is_root or tag == "g")
            clean.append(visit(child, depth + 1))
        return clean

    clean = visit(root, 0, True)
    if "viewBox" in clean.attrib:
        box = numbers(clean.attrib["viewBox"], budget)
        require(len(box) == 4)
    else:
        require("width" in clean.attrib and "height" in clean.attrib)
        box = [0, 0, *[numbers(clean.attrib[k], budget)[0] for k in ("width", "height")]]
    w, h = box[2:]
    require(min(w, h) > 0 and max(w, h) <= 16 * min(w, h))
    width, height = (max(1, round(SIDE * w / max(w,h))),
                     max(1, round(SIDE * h / max(w,h))))
    clean.set("xmlns", NS)
    clean.set("viewBox", " ".join(str(x) for x in box))
    clean.set("width", str(width))
    clean.set("height", str(height))
    return ET.tostring(clean, encoding="utf-8"), (width, height)


def render(body):
    """Return original digest and a padded, independently fingerprinted PNG."""
    from PIL import Image
    sanitized, size = sanitize(body)
    result = subprocess.run(["rsvg-convert", "--format=png"], input=sanitized,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            timeout=8, check=False,
                            env={"PATH":os.defpath,"LC_ALL":"C.UTF-8"})
    require(result.returncode == 0 and 0 < len(result.stdout) <= raster.MAX_BYTES)
    with Image.open(io.BytesIO(result.stdout)) as img:
        require(img.format == "PNG" and img.size == size)
        canvas = Image.new("RGBA", (size[0]+2*PAD, size[1]+2*PAD), (0,0,0,0))
        canvas.paste(img.convert("RGBA"), (PAD,PAD))
    output = io.BytesIO()
    canvas.save(output, format="PNG")
    png = output.getvalue()
    return {"sourceSha256": hashlib.sha256(body).hexdigest(),
            "rendererProfile": "go-svg-simple-rsvg-v1",
            "fingerprint": raster.fingerprint("image/png", png),
            "reviewOnly": True, "publicationAllowed": False}, png
