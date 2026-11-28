"""Read-only schema audit of the official BnF CCFr library export.

No record content, names, addresses, contact details or GPS are emitted.
A schema signal is not a publication proof.
"""
from collections import Counter
from io import BytesIO
import json
import re
from urllib.request import Request, build_opener
from xml.etree.ElementTree import iterparse

from ptitesondes_national_cultural_directory_probe import NoRedirect

URL = "https://transfert.bnf.fr/link/33f33821-b90a-48fb-8736-3e4a191700ee"
MAX_BYTES = 40_000_000
MAX_NODES = 600_000
MAX_DEPTH = 40
MAX_PATHS = 2000
TAG = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,79}")


def fetch_export(opener=None):
    reader = opener or build_opener(NoRedirect()).open
    request = Request(URL, headers={"User-Agent": "PtitesOndesCCFrSchema/1.0",
                                    "Accept": "application/xml,text/xml,application/octet-stream,application/force-download"})
    with reader(request, timeout=60) as response:
        if response.status != 200 or response.geturl() != URL:
            raise ValueError("unexpected_export_response")
        raw = response.read(MAX_BYTES + 1)
    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("invalid_export_size")
    return raw


def inspect_schema(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("invalid_export_size")
    # Reject DTD/entity declarations before parsing and refuse alternate
    # encodings with embedded NULs. No XInclude, external parser or resolver.
    if b"\x00" in raw or re.search(br"<!\s*(?:DOCTYPE|ENTITY)\b", raw, re.I):
        raise ValueError("unsafe_xml")
    header = re.match(br'\s*(?:\xef\xbb\xbf)?\s*<\?xml\b[^?]{0,200}\?>', raw)
    if header:
        encoding = re.search(br'encoding\s*=\s*["\']([^"\']+)["\']', header.group(), re.I)
        if encoding and encoding.group(1).lower() not in (b"utf-8", b"utf8", b"iso-8859-1", b"us-ascii", b"windows-1252"):
            raise ValueError("unsupported_xml_encoding")
    stack, paths, nodes = [], Counter(), 0
    for event, elem in iterparse(BytesIO(raw), events=("start", "end")):
        if event == "start":
            name = elem.tag.rsplit("}", 1)[-1]
            if not TAG.fullmatch(name):
                raise ValueError("invalid_schema_tag")
            stack.append(name)
            nodes += 1
            if len(stack) > MAX_DEPTH or nodes > MAX_NODES:
                raise ValueError("xml_budget_exceeded")
            paths["/".join(stack)] += 1
            if len(paths) > MAX_PATHS:
                raise ValueError("schema_budget_exceeded")
        else:
            stack.pop()
            elem.clear()
    return {"bytes": len(raw), "nodes": nodes, "distinct_paths": len(paths),
            "schema_paths": dict(paths.most_common(80)),
            "publication_ready": False, "public_writes": 0}


if __name__ == "__main__":
    try:
        print(json.dumps(inspect_schema(fetch_export()), sort_keys=True))
    except (OSError, ValueError, SyntaxError, OverflowError, UnicodeError):
        print("::error::CCFr official export or XML schema unavailable")
        raise SystemExit(1) from None
