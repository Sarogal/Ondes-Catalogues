"""Read-only raster research from fresh, signed official HTML.

No private input, publication path, cross-origin browser requests, redirects,
arbitrary CLI URL, credentials, or unbounded query parameters.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
from datetime import date
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
import tempfile
from time import monotonic
from urllib.parse import parse_qsl, urlsplit, urlunsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "festival-automation"))

from grossesondes_existing_official_updates import (
    signed_rotation, page, home_matches_edition, linked_pages, fold, _EditionTitle,
)
from grossesondes_official_html_edition import (
    VisibleText, explicit_ranges, dominant_visible_range, fold as calendar_fold, CANCEL,
)
from dns_pinned_https import DNSPinnedHTTPSConnection, OfficialHTTPStatusError, safe_public_url, fetch_public_html
from grossesondes_official_poster_ocr import (
    MAX_BYTES, MIME_FORMAT, recognize_poster, poster_review_claims, _valid_cached_words,
    MIN_REVIEW_CONFIDENCE, normalized_image, parse_tsv, MAX_TSV, poster_word_lines,
)

MAX_HOSTS = 4
MAX_SECONDS = 150


def raster_url(url):
    """Explicit, bounded raster path and typed image transformation options."""
    if not isinstance(url, str) or not 12 <= len(url) <= 800:
        return False
    try:
        p = urlsplit(url)
        base = urlunsplit((p.scheme, p.netloc, p.path, "", ""))
        if (p.fragment or safe_public_url(base) != base
                or any(ord(c) < 33 or ord(c) > 126 for c in url)
                or not re.fullmatch(r"/[A-Za-z0-9_./-]+\.(?:jpg|jpeg|png|webp)", p.path, re.I)
                or any(x in (".", "..") for x in p.path.split("/"))
                or len(p.query) > 180):
            return False
        if not p.query:
            return True
        pairs = parse_qsl(p.query, strict_parsing=True, max_num_fields=4)
        if len(dict(pairs)) != len(pairs):
            return False
        for k, v in pairs:
            if k == "enable-io" and v == "true":
                continue
            if k == "enable" and v == "upscale":
                continue
            if k == "width" and re.fullmatch(r"[0-9]{2,4}", v) and 64 <= int(v) <= 1920:
                continue
            if k == "crop" and re.fullmatch(r"[0-9]{1,2}(?:\.[0-9]{1,4})?:[0-9]{1,2}(?:\.[0-9]{1,4})?", v):
                if all(0 < float(x) <= 20 for x in v.split(":")):
                    continue
            return False
        # Only allow a percent-encoded colon in the original query.
        return bool(pairs) and not re.search(r"%(?!3[aA])|[+;]", p.query)
    except (ValueError, TypeError, UnicodeError):
        return False


def larger_declared_raster(url, srcset):
    """Select a better declared width of the exact same raster, review only.

    Never synthesize a CDN request, switch host/path, change crop, enable new upscaling, or trust
    descriptors without matching typed query parameters. The existing byte,
    pixel and network limits still apply to the single selected raster.
    """
    if not raster_url(url) or not isinstance(srcset, str) or not 0 < len(srcset) <= 12000:
        return url
    base = urlsplit(url)
    original = dict(parse_qsl(base.query))
    if "width" not in original:
        return url
    width = int(original.pop("width"))
    best = url
    entries = srcset.split(",")
    if len(entries) > 20:
        return url
    for entry in entries:
        match = re.fullmatch(r"\s*(\S+)\s+([0-9]{2,4})w\s*", entry)
        if not match:
            continue
        variant, descriptor = match.groups()
        if not raster_url(variant):
            continue
        parsed = urlsplit(variant)
        if (parsed.scheme, parsed.netloc, parsed.path) != (base.scheme, base.netloc, base.path):
            continue
        params = dict(parse_qsl(parsed.query))
        declared = params.pop("width", None)
        # A declared srcset may omit the source fallback's upscale flag.
        # Never add upscaling or accept a different crop/transformation.
        compatible = (params == original or
                      (original.get("enable") == "upscale" and
                       params == {k: v for k, v in original.items() if k != "enable"}))
        if declared != descriptor or not compatible:
            continue
        # Bound the research to the existing supported width range.
        if width < int(declared) <= 1920:
            best, width = variant, int(declared)
    return best


def candidates(html, site, row, *, prefer_large=False):
    if not isinstance(html, str) or len(html) > 650_000 or safe_public_url(site) != site:
        return []
    year = date.fromisoformat(row["startDate"]).year
    brand = [x for x in fold(row["name"]).split() if x not in ("festival", "fest", str(year))]
    if len("".join(brand)) < 3:
        return []
    host = urlsplit(site).hostname

    class Images(VisibleText):
        def __init__(self):
            super().__init__()
            self.urls = set()

        def handle_starttag(self, tag, attrs):
            a = dict(attrs)
            if tag in ("nav", "footer", "aside", "header"):
                attrs = list(attrs) + [("hidden", None)]
            if (tag == "img" and not self.hidden() and "hidden" not in a
                    and a.get("aria-hidden") != "true"
                    and not re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                                      a.get("style") or "", re.I)
                    and len(self.urls) < 4):
                url = a.get("src")
                if raster_url(url) and urlsplit(url).hostname != host:
                    filename = fold(urlsplit(url).path.rsplit("/", 1)[-1])
                    label = fold(" ".join((a.get(k) or "")[:300] for k in ("alt", "title")))
                    years = set(re.findall(r"\b20[2-4]\d\b", filename + " " + label))
                    if (years == {str(year)} and all(x in filename.split() for x in brand)
                            and not re.search(r"\b(?:logo|sponsor|partenaire|favicon|icon|thumbnail|thumb)\b", filename + " " + label)):
                        self.urls.add(larger_declared_raster(url, a.get("srcset"))
                                      if prefer_large else url)
            super().handle_starttag(tag, attrs)

    parser = Images()
    parser.feed(html)
    parser.close()
    return sorted(parser.urls)


def read_raster(url):
    if not raster_url(url):
        raise ValueError("Invalid raster request")
    p = urlsplit(url)
    conn = DNSPinnedHTTPSConnection(p.hostname, port=443, timeout=8,
                                    context=ssl.create_default_context())
    try:
        conn.request("GET", p.path + ("?" + p.query if p.query else ""),
                     headers={"User-Agent": "GrossesOndesRasterResearch/1.0",
                              "Accept": "image/jpeg,image/png,image/webp",
                              "Accept-Encoding": "identity"})
        response = conn.getresponse()
        if response.status != 200:
            raise OfficialHTTPStatusError(response.status)
        mime = (response.getheader("Content-Type") or "").split(";", 1)[0].lower().strip()
        if mime not in MIME_FORMAT or response.getheader("Content-Encoding", "identity").lower() != "identity":
            raise ValueError("Unsupported raster")
        size = response.getheader("Content-Length")
        if size is not None and (not size.isascii() or not size.isdecimal()
                                 or len(size) > 8 or not 0 < int(size) <= MAX_BYTES):
            raise ValueError("Excessive raster length")
        deadline = monotonic() + 18
        body = bytearray()
        while True:
            if monotonic() >= deadline:
                raise TimeoutError("Raster budget")
            block = response.read1(min(65536, MAX_BYTES + 1 - len(body)))
            if not block:
                break
            body.extend(block)
            if len(body) > MAX_BYTES:
                raise ValueError("Excessive raster bytes")
        if not body or (size is not None and len(body) != int(size)):
            raise ValueError("Incomplete raster")
        return mime, bytes(body)
    finally:
        conn.close()


def read_external_poster(url, *, read=None, recognize=None):
    """Fresh bounded OCR; no cache, credentials, redirects or field authority."""
    read = read or read_raster
    recognize = recognize or recognize_poster
    result = {"status": "unqualified", "review_only": True}
    if not raster_url(url):
        return result
    try:
        mime, body = read(url)
        if mime not in MIME_FORMAT or not isinstance(body, bytes) or not 0 < len(body) <= MAX_BYTES:
            raise ValueError("Invalid external raster")
        words = recognize(mime, body)
        if not _valid_cached_words(words):
            raise ValueError("Invalid external OCR")
        result.update(status="review_only", sha256=sha256(body).hexdigest(), words=words)
    except OfficialHTTPStatusError as exc:
        result["status"] = "rate_limited" if exc.status_code == 429 else "http_rejected"
    except (OSError, ValueError, TypeError, UnicodeError, ImportError,
            subprocess.SubprocessError, Warning):
        result["status"] = "image_or_ocr_unavailable"
    return result


def exact_root_dates(parsed, row):
    """Require an actual visible current interval, not merely a year token."""
    try:
        start = date.fromisoformat(row["startDate"])
        end = date.fromisoformat(row["endDate"])
    except (ValueError, TypeError, KeyError):
        return False
    if start.year != end.year or end < start:
        return False
    blocks = [b for b in parsed.blocks if b["scope"] == "main"] or parsed.relevant()
    ranges = {(first, last) for block in blocks
              for _, _, first, last in explicit_ranges(calendar_fold(block["text"]), start.year)}
    return dominant_visible_range(ranges) == (start, end)


def titled_future_announcement(html, parsed, row):
    """Review-only fallback: exact signed-site title and explicit future announcement.

    Never accept a brand from the navigation, a year in a filename, or dates
    from the preceding edition. The separate exact_root_dates gate still applies.
    """
    try:
        start = date.fromisoformat(row["startDate"])
        end = date.fromisoformat(row["endDate"])
        name = fold(row["name"])
    except (ValueError, TypeError, KeyError):
        return False
    brand = re.sub(r"\s+20[2-4]\d$", "", name)
    if len(brand.replace(" ", "")) < 8 or name != brand + " " + str(start.year):
        return False
    title = _EditionTitle()
    title.feed(html)
    title.close()
    label = fold(" ".join(title.parts))
    if label not in (brand, name, "accueil " + brand, "home " + brand):
        return False
    blocks = [b for b in parsed.blocks if b["scope"] == "main"] or parsed.relevant()
    if any(CANCEL.search(calendar_fold(b["text"])) for b in parsed.blocks):
        return False
    for block in blocks:
        if block["tag"] not in ("p", "h1", "h2", "h3"):
            continue
        value = calendar_fold(block["text"])
        for offset, _, first, last in explicit_ranges(value, start.year):
            if (first, last) == (start, end) and re.search(
                r"\b(?:preparez[ -]vous pour le|rendez[ -]vous le|prochaine edition\s*(?:le|du)?|save the date)\s*[:!]?\s*$",
                value[max(0, offset - 90):offset]
            ):
                return True
    return False


def linked_surface_status(html, row):
    """A linked page can nominate a raster, but never inherit edition proof.

    Explicit old headings, conflicting calendar dates and cancellation are
    rejected before reading image bytes. Neutral access pages stay research
    only; an image can still be examined, but not supply contextual claims.
    """
    parsed = page(html)
    start = date.fromisoformat(row["startDate"])
    end = date.fromisoformat(row["endDate"])
    title = _EditionTitle()
    title.feed(html)
    title.close()
    blocks = parsed.relevant()
    headings = [" ".join(title.parts)] + [
        b["text"] for b in blocks if b["tag"] == "h1"]
    years = {int(y) for heading in headings
             for y in re.findall(r"\b20[2-4]\d\b", calendar_fold(heading))}
    if years - {start.year}:
        return "LINK_EDITION_CONFLICT"
    if any(CANCEL.search(calendar_fold(b["text"])) for b in parsed.blocks):
        return "LINK_EDITION_CONFLICT"
    ranges = {(first, last) for b in blocks
              for _, _, first, last in explicit_ranges(calendar_fold(b["text"]), start.year)}
    if any(not start <= first <= last <= end
           or (first != last and (first, last) != (start, end))
           for first, last in ranges):
        return "LINK_EDITION_CONFLICT"
    return ("LINK_EXACT_DATES" if dominant_visible_range(ranges) == (start, end)
            else "LINK_CONTEXT_ONLY")


def unordered_identity_flags(row, words):
    """Diagnostic tokens only; never join columns or grant edition proof."""
    if not _valid_cached_words(words) or not words:
        return {}
    try:
        year = str(date.fromisoformat(row["startDate"]).year)
        name = fold(row["name"])
    except (KeyError, ValueError, TypeError):
        return {}
    brand = set(re.sub(r"\b20[2-4]\d\b", "", name).split()) - {"festival", "fest"}
    all_tokens = set(fold(" ".join(w["text"] for w in words)).split())
    strong_tokens = set(fold(" ".join(w["text"] for w in words
                                     if w["confidence"] >= MIN_REVIEW_CONFIDENCE)).split())
    years = {token for token in all_tokens if re.fullmatch(r"20[2-4]\d", token)}
    return {
        "expected_year_token_present": year in years,
        "other_year_token_present": bool(years - {year}),
        "all_brand_tokens_present": bool(brand and brand <= all_tokens),
        "all_strong_brand_tokens_present": bool(brand and brand <= strong_tokens),
        "strong_expected_year_token_present": year in strong_tokens,
        "cancellation_token_present": bool(CANCEL.search(calendar_fold(" ".join(w["text"] for w in words)))),
    }


def alternate_layout_read(mime, body):
    """One local page-layout pass, never combine it with the sparse pass."""
    with tempfile.TemporaryDirectory(prefix="go-external-layout-") as directory:
        path = Path(directory) / "raster.png"
        normalized_image(mime, body, path)
        completed = subprocess.run(
            ["tesseract", str(path), "stdout", "-l", "fra+eng", "--psm", "3", "tsv"],
            shell=False, capture_output=True, timeout=12, check=True,
            env={k: os.environ[k] for k in
                 ("PATH", "LANG", "LC_ALL", "OMP_THREAD_LIMIT", "TESSDATA_PREFIX")
                 if k in os.environ})
        if len(completed.stdout) > MAX_TSV:
            raise ValueError("OCR output exceeds budget")
        return parse_tsv(completed.stdout.decode("utf-8", errors="strict"))


def alternate_access_header_read(mime, body):
    """Use the single alternate pass on a bounded upper poster region."""
    from PIL import Image
    with tempfile.TemporaryDirectory(prefix="go-external-header-") as directory:
        path = Path(directory) / "raster.png"
        normalized_image(mime, body, path)
        with Image.open(path) as image:
            region = image.crop((0, 0, image.width, max(1, image.height * 35 // 100)))
            width = min(region.width * 2, max(region.width, 1600))
            if width > region.width:
                region = region.resize((width, region.height * width // region.width),
                                       Image.Resampling.LANCZOS)
            region.save(path, format="PNG")
        completed = subprocess.run(
            ["tesseract", str(path), "stdout", "-l", "fra+eng", "--psm", "6", "tsv"],
            shell=False, capture_output=True, timeout=12, check=True,
            env={k: os.environ[k] for k in
                 ("PATH", "LANG", "LC_ALL", "OMP_THREAD_LIMIT", "TESSDATA_PREFIX")
                 if k in os.environ})
        if len(completed.stdout) > MAX_TSV:
            raise ValueError("OCR output exceeds budget")
        return parse_tsv(completed.stdout.decode("utf-8", errors="strict"))


def numeric_date_diagnostic(row, words):
    """Recognize a full weekday-labelled numeric date on one geometric line.

    Review-only: do not interpret bare numbers, GPS, prices, stacked
    columns, dates without a year, or a mismatching calendar weekday.
    """
    flags = {"numeric_exact_date": False, "numeric_date_conflict": False}
    if not _valid_cached_words(words) or not words:
        return flags
    lines = poster_word_lines(words)
    if lines is None:
        return flags
    try:
        start = date.fromisoformat(row["startDate"])
        end = date.fromisoformat(row["endDate"])
    except (ValueError, TypeError, KeyError):
        return flags
    weekdays = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
    pattern = re.compile(r"(?<!\w)(" + "|".join(weekdays) +
                         r")\s+(\d{1,2})\s*([./-])\s*(\d{1,2})\s*\3\s*(20[2-4]\d)(?!\d)", re.I)
    for line in lines:
        raw = " ".join(w["text"] for w in line)
        for m in pattern.finditer(raw):
            try:
                value = date(int(m[5]), int(m[4]), int(m[2]))
            except ValueError:
                flags["numeric_date_conflict"] = True
                continue
            if value.weekday() != weekdays.index(m[1].lower()) or not start <= value <= end:
                flags["numeric_date_conflict"] = True
            elif (start == end == value and
                  all(w["confidence"] >= MIN_REVIEW_CONFIDENCE for w in line)):
                flags["numeric_exact_date"] = True
    if flags["numeric_date_conflict"]:
        flags["numeric_exact_date"] = False
    return flags


def postal_location_hints(words):
    """Find explicit postal-code/commune lines, never infer a festival venue.

    These are untrusted search hints only. A sponsor address can look exactly
    like a festival address. Do not emit coordinates or catalogue fields.
    """
    if not _valid_cached_words(words) or not words:
        return []
    lines = poster_word_lines(words)
    if lines is None:
        return []
    hints = set()
    for line in lines:
        if not all(w["confidence"] >= 90 for w in line):
            continue
        raw = " ".join(w["text"] for w in line).strip()
        m = re.fullmatch(r"(?:[Ll]ieu\s*:\s*)?([0-9]{5})\s+([A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ'’ -]{1,65})", raw)
        if not m:
            continue
        postcode, city = m.groups()
        city = city.strip(" -")
        if (len(city) < 2 or len(city.split()) > 7
                or not 1 <= int(postcode[:2]) <= 98
                or re.search(r"\b(?:cedex|france|festival|sponsor|partenaire|billetterie|tickets?|parking|tarif|pass)\b", fold(city))):
            continue
        hints.add((postcode, fold(city)))
    # Conflicting or multiple addresses are not a unique location hint.
    return sorted(hints) if len(hints) == 1 else []


def postal_hint_venue_role(words):
    """Review-only semantic and geometric context of one postal hint.

    A nearby venue-type label is not an event address: a poster can include
    other buildings. An explicit location label is stronger but still not
    edition-bound evidence. Never serialize the words or address.
    """
    out = {"outcome": "NO_UNIQUE_POSTAL_HINT", "event_location_confirmed": False,
           "publication_authorized": False}
    hints = postal_location_hints(words)
    if len(hints) != 1:
        return out
    lines = poster_word_lines(words)
    if lines is None:
        return out
    out["outcome"] = "POSTAL_HINT_WITHOUT_VENUE_ROLE"
    def raw(line):
        return " ".join(w["text"] for w in line).strip()
    def bounds(line):
        return (min(w["box"][0] for w in line),
                min(w["box"][1] for w in line),
                max(w["box"][0] + w["box"][2] for w in line),
                max(w["box"][1] + w["box"][3] for w in line))
    def strong(line):
        return all(w["confidence"] >= 90 for w in line)
    def isolated(index):
        a = bounds(lines[index])
        return not any(max(a[1], b[1]) < min(a[3], b[3])
                       for j, other in enumerate(lines) if j != index
                       for b in (bounds(other),))
    def adjacent(first, second):
        a, b = bounds(first), bounds(second)
        height = max(a[3]-a[1], b[3]-b[1])
        overlap = min(a[2], b[2]) - max(a[0], b[0])
        return (0 <= b[1]-a[3] <= height
                and overlap >= .8 * min(a[2]-a[0], b[2]-b[0])
                and (abs(a[0]-b[0]) <= height/2
                     or abs((a[0]+a[2])-(b[0]+b[2])) <= height))
    addresses = [i for i, line in enumerate(lines)
                 if postal_location_hints(line) == hints and strong(line)]
    if len(addresses) != 1:
        out["outcome"] = "AMBIGUOUS_POSTAL_CONTEXT"
        return out
    index = addresses[0]
    address = lines[index]
    if not isolated(index):
        out["outcome"] = "AMBIGUOUS_POSTAL_CONTEXT"
        return out
    if re.match(r"lieu\s*:", raw(address), re.I):
        out["outcome"] = "EXPLICIT_LOCATION_LABEL_REVIEW_ONLY"
        return out
    if index == 0:
        return out
    previous = lines[index-1]
    if not (strong(previous) and isolated(index-1) and adjacent(previous, address)):
        return out
    label = fold(raw(previous))
    if re.fullmatch(r"(?:lieu(?: du festival| de l evenement)?|adresse du festival|venue)\s*", label):
        out["outcome"] = "EXPLICIT_LOCATION_LABEL_REVIEW_ONLY"
    elif re.fullmatch(r"(?:salle polyvalente|salle des fetes|salle de concerts?|"
                      r"centre culturel|espace culturel|theatre municipal|"
                      r"stade municipal|parc des expositions)", label):
        out["outcome"] = "ADJACENT_VENUE_TYPE_REVIEW_ONLY"
    return out


def dated_access_header_review(row, words):
    """Review one edition-date/location header, corroborated by one postal line.

    The exact weekday/date and city/department/venue must be on adjacent,
    isolated geometric lines in the SAME OCR pass. An independent postal
    line must agree, not merely exist. No OCR field becomes public authority.
    """
    from official_admin_communes import normalize
    verdict = {"outcome": "NO_DATED_ACCESS_HEADER", "publication_authorized": False,
               "event_location_confirmed": False}
    identity = unordered_identity_flags(row, words)
    calendar = numeric_date_diagnostic(row, words)
    if (not identity.get("strong_expected_year_token_present")
            or identity.get("other_year_token_present")
            or identity.get("cancellation_token_present")
            or calendar["numeric_date_conflict"]
            or not calendar["numeric_exact_date"]):
        return verdict
    hints = postal_location_hints(words)
    lines = poster_word_lines(words)
    if len(hints) > 1 or lines is None:
        return verdict
    def raw(line):
        return " ".join(w["text"] for w in line).strip()
    def bounds(line):
        return (min(w["box"][0] for w in line), min(w["box"][1] for w in line),
                max(w["box"][0] + w["box"][2] for w in line),
                max(w["box"][1] + w["box"][3] for w in line))
    def strong(line):
        return all(w["confidence"] >= 90 for w in line)
    def isolated(index):
        a = bounds(lines[index])
        return not any(max(a[1], b[1]) < min(a[3], b[3])
                       for j, other in enumerate(lines) if j != index
                       for b in (bounds(other),))
    def adjacent(first, second):
        a, b = bounds(first), bounds(second)
        height = max(a[3]-a[1], b[3]-b[1])
        overlap = min(a[2], b[2]) - max(a[0], b[0])
        return (0 <= b[1]-a[3] <= height
                and overlap >= .8 * min(a[2]-a[0], b[2]-b[0])
                and (abs(a[0]-b[0]) <= height
                     or abs((a[0]+a[2])-(b[0]+b[2])) <= height))
    place_pattern = re.compile(
        r"([A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ'’ -]{1,65})\s*"
        r"\(\s*(\d{2})\s*\)\s*[·•|–—-]\s*"
        r"(salle polyvalente|salle des f[eê]tes|salle de concerts?|"
        r"complexe sportif|centre culturel|espace culturel|"
        r"th[eé][aâ]tre municipal|stade municipal|parc des expositions)", re.I)
    claims = []
    for index, (first, second) in enumerate(zip(lines, lines[1:])):
        if not (strong(first) and strong(second)
                and isolated(index) and isolated(index+1) and adjacent(first, second)
                and numeric_date_diagnostic(row, first)["numeric_exact_date"]):
            continue
        match = place_pattern.fullmatch(raw(second))
        if match:
            claims.append((normalize(match[1]), match[2]))
    if len(claims) != 1:
        return verdict
    city, dep = claims[0]
    if (not re.fullmatch(r"(?:0[1-9]|[1-8]\d|9[0-5])", dep) or dep == "20"
            or row.get("department") not in (None, "", dep)
            or (row.get("city") and normalize(row["city"]) != city)):
        verdict["outcome"] = "DATED_HEADER_POSTAL_CONFLICT"
        return verdict
    if not hints:
        verdict["outcome"] = "DATED_HEADER_ONLY_REVIEW_ONLY"
        return verdict
    postal, postal_city = hints[0]
    if dep != postal[:2] or city != normalize(postal_city):
        verdict["outcome"] = "DATED_HEADER_POSTAL_CONFLICT"
        return verdict
    verdict["outcome"] = "DATED_HEADER_POSTAL_AGREEMENT_REVIEW_ONLY"
    return verdict


def alternate_layout_diagnostic(row, original, mime, body, recognize):
    """Independent review only; never replace a rejected primary reading."""
    flags = unordered_identity_flags(row, original)
    if (not flags.get("strong_expected_year_token_present")
            or flags.get("other_year_token_present")
            or flags.get("cancellation_token_present")):
        return {"status": "PRIMARY_IDENTITY_CONFLICT_OR_MISSING"}
    try:
        words = recognize(mime, body)
        result = poster_review_claims(row, {"status": "review_only",
                                           "review_only": True, "words": words})
        return {"status": result["status"], "qualification": result["diagnostics"],
                "unordered_identity": unordered_identity_flags(row, words),
                "numeric_calendar": numeric_date_diagnostic(row, words),
                "unique_postal_location_hint": len(postal_location_hints(words)) == 1,
                "postal_venue_role": postal_hint_venue_role(words),
                "dated_access_header": dated_access_header_review(row, words),
                "publication_authorized": False}
    except (OSError, ValueError, TypeError, UnicodeError, ImportError,
            subprocess.SubprocessError, Warning):
        return {"status": "ALTERNATE_UNAVAILABLE"}


def postal_hint_admin_review(row, words, resolver):
    """Check only the administrative existence of one OCR research hint.

    The postal prefix supplies a department consistency check, NOT a full
    postal-code validation or evidence that the event takes place there.
    Never serialize the hint, the administrative result, a URL or GPS.
    """
    from official_admin_communes import normalize, search_url
    verdict = {"outcome": "INELIGIBLE", "lookup_attempted": False,
               "event_location_confirmed": False, "publication_authorized": False}
    if (row.get("lat") is not None or row.get("lon") is not None
            or row.get("showOnMap") is True or row.get("cancelled") is True
            or row.get("status") in ("Annulé", "Reporté")):
        return verdict
    hints = postal_location_hints(words)
    identity = unordered_identity_flags(row, words)
    calendar = numeric_date_diagnostic(row, words)
    if (len(hints) != 1 or not identity.get("strong_expected_year_token_present")
            or identity.get("other_year_token_present")
            or identity.get("cancellation_token_present")
            or calendar["numeric_date_conflict"]):
        return verdict
    postal, city = hints[0]
    department = postal[:2]
    if (not re.fullmatch(r"(?:0[1-9]|[1-8]\d|9[0-5])", department)
            or department == "20"
            or row.get("department") not in (None, "", department)
            or (row.get("city") and normalize(row["city"]) != normalize(city))):
        verdict["outcome"] = "SIGNED_LOCATION_CONFLICT_OR_UNSUPPORTED"
        return verdict
    try:
        expected = search_url(city)
        verdict.update(outcome="ADMIN_UNAVAILABLE_OR_AMBIGUOUS", lookup_attempted=True)
        resolved = resolver(city, department)
        if (isinstance(resolved, dict)
                and resolved.get("publication_authorized") is False
                and normalize(resolved.get("city")) == normalize(city)
                and resolved.get("geoSource") == expected
                and isinstance(resolved.get("codeInsee"), str)
                and re.fullmatch(r"\d{5}", resolved["codeInsee"])
                and resolved["codeInsee"].startswith(department)
                and not any(k in resolved for k in ("historicalInsee", "historicalSource", "geoCity"))):
            verdict["outcome"] = "CURRENT_COMMUNE_DEPARTMENT_MATCH_REVIEW_ONLY"
    except (OSError, TimeoutError, ValueError, TypeError, KeyError, UnicodeError):
        verdict["outcome"] = "ADMIN_UNAVAILABLE_OR_AMBIGUOUS"
    return verdict


def scan(catalogue, today, tick=0, slug=None, *, fetch=fetch_public_html,
         read=read_raster, recognize=recognize_poster,
         alternate=alternate_layout_read, admin_resolver=None,
         header_alternate=alternate_access_header_read):
    report = {"review_only": True, "publication_authorized": False,
              "checked_hosts": 0, "external_candidates": 0, "images_read": 0,
              "postal_admin_checks": 0, "rows": []}
    selected = signed_rotation(catalogue, today, MAX_HOSTS, tick, alternate_order=True)
    if slug is not None:
        selected = [(site, [r for r in rows if r.get("slug") == slug])
                    for i in range(20)
                    for site, rows in signed_rotation(catalogue, today, 60, i)
                    if any(r.get("slug") == slug for r in rows)]
        selected = selected[:1]
    deadline = monotonic() + MAX_SECONDS
    limited_raster_hosts = set()
    alternate_used = False
    for site, rows in selected:
        if monotonic() >= deadline:
            break
        report["checked_hosts"] += 1
        try:
            html = fetch(site)
            parsed = page(html)
        except OfficialHTTPStatusError as exc:
            outcome = "ROOT_RATE_LIMITED" if exc.status_code == 429 else "ROOT_HTTP_REJECTED"
            report["rows"].extend({"slug": r["slug"], "candidates": 0, "outcome": outcome}
                                  for r in rows)
            continue
        except (OSError, ValueError, TypeError, UnicodeError):
            report["rows"].extend({"slug": r["slug"], "candidates": 0,
                                   "outcome": "ROOT_UNAVAILABLE"} for r in rows)
            continue
        eligible = []
        for r in rows:
            if (r.get("cancelled") or r.get("status") in ("Annulé", "Reporté")
                    or not r.get("startDate") or not r.get("endDate")):
                outcome = "ROW_NOT_ELIGIBLE"
            elif not (home_matches_edition(parsed, r, today)
                      or titled_future_announcement(html, parsed, r)):
                outcome = "ROOT_EDITION_UNCONFIRMED"
            elif not exact_root_dates(parsed, r):
                outcome = "ROOT_DATES_UNCONFIRMED"
            else:
                eligible.append(r)
                continue
            report["rows"].append({"slug": r["slug"], "candidates": 0, "outcome": outcome})
        if not eligible:
            continue
        surfaces = [html]
        limited = False
        # Alternate one existing two-link budget between programme and access
        # for signed dated editions without a marker. No extra network requests.
        access_priority = (type(tick) is int and tick % 2 == 0 and any(
            row.get("lat") is None and row.get("lon") is None
            and row.get("showOnMap") is not True for row in eligible))
        for link in linked_pages(site, parsed, prefer_programme=not access_priority,
                                 prefer_access=access_priority)[:2]:
            if monotonic() >= deadline:
                break
            try:
                surfaces.append(fetch(link))
            except OfficialHTTPStatusError as exc:
                if exc.status_code == 429:
                    limited = True
                    break
            except (OSError, ValueError, TypeError, UnicodeError):
                continue
        if limited:
            report["rows"].extend({"slug": r["slug"], "candidates": 0,
                                   "outcome": "LINK_RATE_LIMITED"} for r in eligible)
            continue
        for row in eligible:
            origins = {u: {"ROOT_EXACT_DATES"} for u in candidates(html, site, row, prefer_large=True)}
            rejected_links = 0
            for surface in surfaces[1:]:
                try:
                    status = linked_surface_status(surface, row)
                except (OSError, ValueError, TypeError, UnicodeError, KeyError):
                    rejected_links += 1
                    continue
                if status == "LINK_EDITION_CONFLICT":
                    rejected_links += 1
                    continue
                for u in candidates(surface, site, row, prefer_large=True):
                    origins.setdefault(u, set()).add(status)
            urls = sorted(origins)
            report["external_candidates"] += len(urls)
            diagnostic = {"slug": row["slug"], "candidates": len(urls), "outcome": "NO_CANDIDATE",
                          "linked_surfaces_rejected": rejected_links}
            report["rows"].append(diagnostic)
            if len(urls) != 1 or monotonic() >= deadline:
                if len(urls) > 1:
                    diagnostic["outcome"] = "AMBIGUOUS"
                continue
            url = urls[0]
            diagnostic["candidate_origins"] = sorted(origins[url])
            raster_host = urlsplit(url).hostname
            if raster_host in limited_raster_hosts:
                diagnostic["outcome"] = "RATE_LIMITED_EARLIER"
                continue
            report["images_read"] += 1
            try:
                mime, body = read(url)
                words = recognize(mime, body)
                result = poster_review_claims(row, {"status": "review_only",
                    "review_only": True, "words": words})
                contextual_only = origins[url] == {"LINK_CONTEXT_ONLY"}
                identity = unordered_identity_flags(row, words)
                numeric = numeric_date_diagnostic(row, words)
                postal_hint = len(postal_location_hints(words)) == 1
                diagnostic.update(outcome=result["status"], qualification=result["diagnostics"],
                                  claim_types=[] if contextual_only else sorted(result["claims"]),
                                  unordered_identity=identity,
                                  numeric_calendar=numeric,
                                  unique_postal_location_hint=postal_hint,
                                  postal_venue_role=postal_hint_venue_role(words),
                                  dated_access_header=dated_access_header_review(row, words),
                                  publication_authorized=False)
                # At most one ordinary administrative read per scan, only
                # from a fresh single raster and without other surface conflicts.
                if (admin_resolver is not None and not rejected_links and postal_hint
                        and not result["diagnostics"].get("contradictory_dates")
                        and not result["diagnostics"].get("cancellation_detected")
                        and report["postal_admin_checks"] == 0
                        and monotonic() + 15 < deadline):
                    admin = postal_hint_admin_review(row, words, admin_resolver)
                    diagnostic["postal_admin_review"] = admin
                    report["postal_admin_checks"] += int(admin["lookup_attempted"])
                # A valid postal hint alone can be a sponsor/contact address.
                # The existing single independent layout pass must also be
                # available if that hint lacks edition identity/date/location
                # context. No new raster fetch, OCR budget or authority.
                incomplete_geo_proof = (row.get("lat") is None and row.get("lon") is None
                    and row.get("showOnMap") is not True and not rejected_links
                    and (not postal_hint or
                         result["status"] != "edition_matches_review_only" or
                         diagnostic["dated_access_header"]["outcome"] !=
                         "DATED_HEADER_POSTAL_AGREEMENT_REVIEW_ONLY")
                    and identity.get("strong_expected_year_token_present") is True
                    and not identity.get("other_year_token_present")
                    and not identity.get("cancellation_token_present")
                    and not result["diagnostics"].get("contradictory_dates")
                    and not result["diagnostics"].get("cancellation_detected")
                    and not numeric["numeric_date_conflict"])
                if (not alternate_used and monotonic() + 15 < deadline
                        and (result["diagnostics"].get("ambiguous_line_geometry") is True
                             or incomplete_geo_proof)):
                    alternate_used = True
                    use_header = (incomplete_geo_proof and postal_hint
                                  and not numeric["numeric_exact_date"])
                    diagnostic["alternate_layout"] = alternate_layout_diagnostic(
                        row, words, mime, body, header_alternate if use_header else alternate)
                    diagnostic["alternate_layout"]["mode"] = (
                        "ACCESS_HEADER" if use_header else "FULL_LAYOUT")
            except OfficialHTTPStatusError as exc:
                diagnostic["outcome"] = "RATE_LIMITED" if exc.status_code == 429 else "HTTP_REJECTED"
                if exc.status_code == 429:
                    limited_raster_hosts.add(raster_host)
            except (OSError, ValueError, TypeError, UnicodeError, ImportError,
                    subprocess.SubprocessError, Warning):
                diagnostic["outcome"] = "RASTER_OR_OCR_UNAVAILABLE"
            # Maximum one raster read per signed host per run.
            break
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalogue", required=True, type=Path)
    parser.add_argument("--tick", type=int, default=0)
    parser.add_argument("--slug")
    args = parser.parse_args()
    if args.catalogue.stat().st_size > 10_000_000:
        raise ValueError("Catalogue budget")
    from official_admin_communes import verified_unique_current_commune
    print(json.dumps(scan(json.loads(args.catalogue.read_text(encoding="utf-8")),
                          date.today().isoformat(), args.tick, args.slug,
                          admin_resolver=verified_unique_current_commune), indent=2))

