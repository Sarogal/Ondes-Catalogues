"""Adapt private directory observations into untrusted scheduler hints.

Never write the private index to public Git. Exact agreement of public IDs
and normalized labels is a routing hint only; the independent client remains
the only source of admission evidence. No private artist IDs or labels are
returned. Malformed or ambiguous buckets cannot supply candidate pairs.
"""
import datetime as dt
import json
import re
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import URLError
from collections import defaultdict

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract
from scripts import music_international_admission_scheduler as scheduler

SCHEMA = "grossesondes.music.existing-directory-index.v1"


def hints(index, *, today):
    scope.require(type(today) is dt.date and isinstance(index, dict)
                  and index.get("schema") == SCHEMA
                  and index.get("publicationAllowed") is False
                  and type(index.get("approvalsProposed")) is int
                  and index["approvalsProposed"] == 0
                  and isinstance(index.get("nameBuckets"), dict)
                  and len(index["nameBuckets"]) <= scheduler.MAX_HINTS)
    as_of = dt.date.fromisoformat(index["asOf"])
    scope.require(as_of <= today)
    pairs = set()
    owners = defaultdict(set)
    valid = []
    for key, bucket in index["nameBuckets"].items():
        scope.require(isinstance(key, str) and bool(key) and len(key) <= 160
                      and isinstance(bucket, dict)
                      and isinstance(bucket.get("observations"), list)
                      and len(bucket["observations"]) <= 100
                      and bucket.get("identityAuthenticated") is False
                      and bucket.get("genreAuthenticated") is False
                      and bucket.get("publicationAllowed") is False
                      and bucket.get("concertVerified") is False)
        ids = defaultdict(set)
        for row in bucket["observations"]:
            scope.require(isinstance(row, dict)
                          and row.get("normalizedName") == key
                          and row.get("identityAuthenticated") is False
                          and row.get("genreAuthenticated") is False
                          and row.get("publicationAllowed") is False)
            source, ident = row.get("source"), row.get("externalId")
            scope.require((source == "wikidata" and contract.qid(ident))
                          or (source == "musicbrainz" and contract.mbid(ident)))
            scope.require(dt.date.fromisoformat(row["observedAt"]) <= as_of)
            ids[source].add(ident)
            owners[(source, ident)].add(key)
        if (bucket.get("directoryNameOverlap") is not True
                or bucket.get("identifierConflictOrAlias") is not False
                or set(ids) != {"wikidata", "musicbrainz"}
                or any(len(values) != 1 for values in ids.values())):
            continue
        q, m = next(iter(ids["wikidata"])), next(iter(ids["musicbrainz"]))
        valid.append((key, q, m))
    for key, q, m in valid:
        if owners["wikidata", q] == {key} and owners["musicbrainz", m] == {key}:
            pairs.add((q, m))
    return [{"wikidataId": q, "musicbrainzId": m, "blockedDates": 0}
            for q, m in sorted(pairs)]

INDEX_URL = ("https://api.github.com/repos/Sarogal/GrossesOndes/contents/"
             "automation/concerts/intake/music-existing-directory-index.json?ref=main")
MAX_INDEX_BYTES = 16_000_000
RESEARCH_URL = ("https://api.github.com/repos/Sarogal/GrossesOndes/contents/"
                "automation/concerts/intake/music-encyclopedia-research.json?ref=main")
MAX_RESEARCH_BYTES = 48_000_000
PRIVATE_MAIN_URL = 'https://api.github.com/repos/Sarogal/GrossesOndes/git/ref/heads/main'
MEMORY_URL = ('https://api.github.com/repos/Sarogal/GrossesOndes/contents/'
              'automation/concerts/intake/musicbrainz-match-history.json?ref=main')
MAX_MEMORY_BYTES = 48_000_000
MAX_REF_BYTES = 16_000
SHA = re.compile(r'[0-9a-f]{40}')



class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_private_index(token, *, opener=None):
    """Read the fixed private directory index."""
    return _read_private(token, INDEX_URL, MAX_INDEX_BYTES, opener=opener)


def read_private_research(token, *, opener=None):
    """Read the fixed paginated research checkpoint; never log raw content."""
    return _read_private(token, RESEARCH_URL, MAX_RESEARCH_BYTES, opener=opener)


def read_private_match_snapshot(token, *, opener=None):
    """Read both fixed documents at one authenticated private main commit."""
    ref = _read_private(token, PRIVATE_MAIN_URL, MAX_REF_BYTES, opener=opener)
    scope.require(isinstance(ref, dict) and ref.get("ref") == "refs/heads/main"
                  and isinstance(ref.get("object"), dict)
                  and ref["object"].get("type") == "commit")
    sha = ref["object"].get("sha")
    scope.require(isinstance(sha, str) and SHA.fullmatch(sha))
    memory = _read_private(token, MEMORY_URL.removesuffix("main") + sha,
                           MAX_MEMORY_BYTES, opener=opener)
    research = _read_private(token, RESEARCH_URL.removesuffix("main") + sha,
                             MAX_RESEARCH_BYTES, opener=opener)
    return memory, research


def _read_private(token, url, max_bytes, *, opener=None):
    pinned = any(max_bytes == bound
                 and url.startswith(fixed.removesuffix("main"))
                 and SHA.fullmatch(url[len(fixed.removesuffix("main")):])
                 for fixed, bound in ((MEMORY_URL, MAX_MEMORY_BYTES),
                                      (RESEARCH_URL, MAX_RESEARCH_BYTES)))
    scope.require(pinned or (url, max_bytes) in ((INDEX_URL, MAX_INDEX_BYTES),
                                     (RESEARCH_URL, MAX_RESEARCH_BYTES),
                                     (PRIVATE_MAIN_URL, MAX_REF_BYTES)))
    scope.require(isinstance(token, str) and 1 <= len(token) <= 1024
                  and token.isascii() and all(32 < ord(c) < 127 for c in token))
    opener = opener if opener is not None else build_opener(ProxyHandler({}), NoRedirect())
    req = Request(url, headers={
        "Authorization": "Bearer " + token,
        "Accept": ("application/vnd.github+json" if url == PRIVATE_MAIN_URL
                   else "application/vnd.github.raw+json"),
        "X-GitHub-Api-Version": "2022-11-28",
        "Accept-Encoding": "identity",
        "User-Agent": "GrossesOndes-MusicIntake/1.0"})
    try:
        with opener.open(req, timeout=20) as response:
            scope.require(response.status == 200 and response.geturl() == url)
            scope.require((response.headers.get("Content-Encoding") or "identity").lower() == "identity")
            raw = response.read(max_bytes + 1)
        scope.require(0 < len(raw) <= max_bytes)
        def unique(pairs):
            obj = {}
            for key, value in pairs:
                scope.require(key not in obj)
                obj[key] = value
            return obj
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    except (URLError, OSError, ValueError, TypeError, RecursionError):
        raise ValueError("Private directory index unavailable or invalid") from None
