#!/usr/bin/env python3
"""Bounded, resumable WDQS research pages. No official identity or event proof.

A page and its checkpoint are the same immutable output file. The next page
must reference the preceding page. No external URL, artist name or private
registry is accepted as a network input. No credentials or catalogue writes.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import gzip
import io
import zlib
from email.utils import parsedate_to_datetime
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import (build_opener, HTTPRedirectHandler, ProxyHandler,
                            Request)
from zoneinfo import ZoneInfo

SCHEMA = "grossesondes.music.wikidata-page.v1"
ENDPOINT = "https://query-next.wikidata.org/sparql"
BACKEND_TIMEOUT = "20s"
USER_AGENT = "GrossesOndes-MusicResearch/1.0 (https://grosses-ondes.fr/)"
# Resolve the shared reviewed taxonomy from this checkout, including when
# the collector is invoked as a standalone script from another directory.
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.music_international_genre_taxonomy import GENRES as REVIEWED_GENRES

# Preserve the original three positions and labels for existing checkpoints.
GENRES = {"Q38848": "heavy metal music", "Q83270": "hard rock", "Q3071": "punk rock"}
GENRES.update({qid: label for qid, label in REVIEWED_GENRES.items() if qid not in GENRES})
MAX_ARTISTS = 100
MAX_ROWS = 5_000
MAX_BYTES = 2_000_000
TIMEOUT = 25
QID = re.compile(r"Q[1-9][0-9]{0,15}")
ENTITY = "http://www.wikidata.org/entity/"


class PageError(ValueError):
    """No checkpoint advancement for incomplete or invalid responses."""


class ServiceHeld(PageError):
    def __init__(self, status, retry_after=None):
        super().__init__("Wikidata service held: " + status)
        self.status = status
        self.retry_after = retry_after


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def valid_qid(value):
    return isinstance(value, str) and QID.fullmatch(value) is not None


def query(genre, after="", limit=MAX_ARTISTS):
    if genre not in GENRES or (after != "" and not valid_qid(after)):
        raise PageError("Invalid genre or cursor")
    if type(limit) is not int or not 1 <= limit <= MAX_ARTISTS:
        raise PageError("Invalid page size")
    cursor = ('FILTER(STR(?item) > "' + ENTITY + after + '")') if after else ""
    # LIMIT applies to DISTINCT entities, BEFORE expanding optional claims.
    # This prevents a multi-genre/multi-MBID artist being split across pages.
    # English then French label; a QID-only item stays out of this seed route.
    # Solo artists need a MusicBrainz artist identifier; broad human genre
    # claims are not enough. Exact genre, not text or unbounded graph traversal.
    return f"""PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?item ?itemLabel ?mbid ?genreLabel ?officialWebsite WHERE {{
  {{
    SELECT DISTINCT ?item WHERE {{
      ?item wdt:P136 wd:{genre} ; wdt:P31 ?kind .
      VALUES ?kind {{ wd:Q215380 wd:Q5 }}
      FILTER(?kind != wd:Q5 || EXISTS {{ ?item wdt:P434 ?artistId }})
      FILTER(EXISTS {{ ?item rdfs:label ?en FILTER(LANG(?en) = "en") }}
          || EXISTS {{ ?item rdfs:label ?fr FILTER(LANG(?fr) = "fr") }})
      {cursor}
    }}
    ORDER BY STR(?item)
    LIMIT {limit}
  }}
  OPTIONAL {{ ?item rdfs:label ?enLabel FILTER(LANG(?enLabel) = "en") }}
  OPTIONAL {{ ?item rdfs:label ?frLabel FILTER(LANG(?frLabel) = "fr") }}
  BIND(COALESCE(?enLabel, ?frLabel) AS ?itemLabel)
  OPTIONAL {{ ?item wdt:P434 ?mbid }}
  OPTIONAL {{ ?item wdt:P856 ?officialWebsite }}
  BIND("{GENRES[genre]}" AS ?genreLabel)
}}
ORDER BY STR(?item)
"""


def retry_seconds(value):
    # Respect both delta-seconds and HTTP-date, never retry early.
    if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 12:
        return max(60, int(value))
    if isinstance(value, str) and len(value) <= 128:
        try:
            deadline = parsedate_to_datetime(value)
            if deadline.tzinfo is not None:
                seconds = (deadline - dt.datetime.now(dt.timezone.utc)).total_seconds()
                return max(60, int(seconds) + 1)
        except (ValueError, TypeError, OverflowError):
            pass
    return 3600


def fetch(sparql):
    opener = build_opener(ProxyHandler({}), NoRedirect())
    req = Request(ENDPOINT, data=urlencode({"query": sparql, "timeout": BACKEND_TIMEOUT}).encode("ascii"),
                  headers={"User-Agent": USER_AGENT,
                           "Accept": "application/sparql-results+json",
                           "Content-Type": "application/x-www-form-urlencoded",
                           "Accept-Encoding": "gzip, deflate"}, method="POST")
    try:
        with opener.open(req, timeout=TIMEOUT) as response:
            # WDQS can signal incomplete/limited query results via headers.
            if response.headers.get("X-Sparql-MaxRows") or response.headers.get("X-Sparql-Partial-Results"):
                raise PageError("Potential partial SPARQL response")
            encoding = (response.headers.get("Content-Encoding") or "identity").strip().lower()
            raw = response.read(MAX_BYTES + 1)
    except HTTPError as exc:
        raise ServiceHeld("http_" + str(exc.code), retry_seconds(exc.headers.get("Retry-After"))) from None
    except (URLError, OSError, TimeoutError):
        raise ServiceHeld("network_unavailable", 3600) from None
    if len(raw) > MAX_BYTES:
        raise PageError("SPARQL page exceeds byte budget")
    try:
        if encoding == "gzip":
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
                raw = stream.read(MAX_BYTES + 1)
        elif encoding == "deflate":
            decoder = zlib.decompressobj()
            raw = decoder.decompress(raw, MAX_BYTES + 1)
            if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
                raise PageError("Incomplete or oversized deflate response")
        elif encoding != "identity":
            raise PageError("Unsupported SPARQL response encoding")
        if len(raw) > MAX_BYTES:
            raise PageError("Decoded SPARQL page exceeds byte budget")
        data = json.loads(raw)
    except PageError:
        raise
    except (ValueError, UnicodeError, OSError, EOFError, zlib.error):
        raise PageError("Invalid SPARQL JSON or compressed response") from None
    return data


def qid_from_row(row):
    if not isinstance(row, dict):
        raise PageError("Invalid SPARQL binding")
    item, label = row.get("item"), row.get("itemLabel")
    if not isinstance(item, dict) or item.get("type") != "uri":
        raise PageError("Missing entity")
    uri = item.get("value")
    if not isinstance(uri, str) or not uri.startswith(ENTITY):
        raise PageError("Unexpected entity origin")
    qid = uri[len(ENTITY):]
    if not valid_qid(qid):
        raise PageError("Invalid entity identifier")
    if (not isinstance(label, dict) or label.get("type") != "literal"
            or not isinstance(label.get("value"), str)
            or not 1 <= len(label["value"].strip()) <= 160
            or any(ord(c) < 32 or ord(c) == 127 for c in label["value"])):
        raise PageError("Missing or unusable artist label")
    return qid


def make_page(genre, today, *, previous=None, limit=MAX_ARTISTS, request=fetch):
    if type(today) is not dt.date:
        raise PageError("Invalid observation date")
    after = ""
    if previous is not None:
        if (not isinstance(previous, dict) or previous.get("schema") != SCHEMA
                or previous.get("genreQid") != genre or previous.get("publicationAllowed") is not False
                or previous.get("approvalsProposed") != 0
                or previous.get("complete") is not False
                or not valid_qid(previous.get("nextCursor"))):
            raise PageError("Invalid or completed prior page")
        after = previous["nextCursor"]
        # Reconstruct the prior cursor from its actual validated bindings;
        # never trust a cursor that silently skips entities.
        old = previous.get("results", {}).get("bindings")
        if not isinstance(old, list) or not 1 <= len(old) <= MAX_ROWS:
            raise PageError("Invalid previous page rows")
        keys = [qid_from_row(row) for row in old]
        if keys != sorted(keys) or keys[-1] != after:
            raise PageError("Inconsistent previous checkpoint")
    sparql = query(genre, after, limit)
    data = request(sparql)
    if (not isinstance(data, dict) or not isinstance(data.get("results"), dict)
            or not isinstance(data["results"].get("bindings"), list)):
        raise PageError("Invalid SPARQL result envelope")
    rows = data["results"]["bindings"]
    if len(rows) > MAX_ROWS:
        raise PageError("SPARQL page exceeds row budget")
    keys = [qid_from_row(row) for row in rows]
    if keys != sorted(keys) or any(key <= after for key in keys):
        raise PageError("Out-of-order or overlapping page")
    unique = sorted(set(keys))
    if len(unique) > limit:
        raise PageError("SPARQL page exceeds entity budget")
    return {"schema": SCHEMA, "genreQid": genre, "source": ENDPOINT,
            "sourceLicense": "CC0-1.0", "observedAt": today.isoformat(),
            "querySha256": hashlib.sha256(sparql.encode("utf-8")).hexdigest(),
            "previousCursor": after, "nextCursor": unique[-1] if unique else after,
            "complete": len(unique) < limit, "artistCount": len(unique),
            "rowCount": len(rows), "pageSize": limit,
            "results": {"bindings": rows}, "identityAuthenticated": False,
            "genreAuthenticated": False, "concertVerified": False,
            "publicationAllowed": False, "approvalsProposed": 0}


def save_new_page(path, page):
    # Link a completed temporary file into a *new* name. Never overwrite an
    # older page: a crash or a failed fetch cannot discard unconsumed evidence.
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump(page, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
            os.link(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--genre", required=True, choices=sorted(GENRES))
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=MAX_ARTISTS)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Output already exists; preserve the immutable page")
    prior = json.loads(args.previous.read_text("utf-8")) if args.previous else None
    try:
        page = make_page(args.genre, dt.datetime.now(ZoneInfo("Europe/Paris")).date(),
                         previous=prior, limit=args.limit)
        save_new_page(args.out, page)
    except ServiceHeld as exc:
        # A caller/scheduler must respect this delay before the next request.
        # This command itself does not retry, spin, rotate IPs or bypass limits.
        print("Wikidata held:", exc.status, "retry not before", exc.retry_after, "seconds")
        return 75
    except (PageError, OSError, ValueError):
        print("Wikidata page held; no new checkpoint committed.")
        return 1
    print("Private research page:", page["artistCount"], "entities;", page["rowCount"], "rows; zero approvals.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
