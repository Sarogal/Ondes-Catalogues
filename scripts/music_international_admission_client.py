"""Bounded independent international music evidence retrieval.

Only public directory identifiers are transmitted, to two fixed HTTPS APIs.
No redirects, arbitrary URLs, candidate/event content, credentials, collector
reports, or publication writes. One verification pair per client invocation;
a future scheduler must enforce persistent service-wide rate limits and holds.
"""
import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import (Request, build_opener, ProxyHandler,
                            HTTPRedirectHandler)
from email.utils import parsedate_to_datetime
import datetime as dt

from scripts import music_international_admission_contract as contract

WD = "https://www.wikidata.org/wiki/Special:EntityData/"
MB = "https://musicbrainz.org/ws/2/artist/"
USER_AGENT = "GrossesOndes-MusicAdmission/1.0 (https://grosses-ondes.fr/)"
MAX_BYTES = 2_000_000
TIMEOUT = 15


class ServiceHeld(ValueError):
    def __init__(self, source, status, retry_after=3600):
        self.source = source
        self.status = status
        self.retry_after = retry_after
        super().__init__(f"{source} held: {status}")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def retry_after(value, now=None):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,12}", value):
        return max(60, int(value))
    if isinstance(value, str) and len(value) <= 128:
        try:
            date = parsedate_to_datetime(value)
            if date.tzinfo is not None:
                now = now or dt.datetime.now(dt.timezone.utc)
                return max(60, int((date - now).total_seconds()) + 1)
        except (ValueError, TypeError, OverflowError):
            pass
    return 3600


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def decode(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError("Oversized directory response")
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    if not isinstance(data, dict):
        raise ValueError("Invalid directory response")
    return data


class Client:
    def __init__(self, opener=None):
        self.opener = opener if opener is not None else build_opener(
            ProxyHandler({}), NoRedirect())
        self.used = False

    def _read(self, url, source):
        req = Request(url, headers={"User-Agent": USER_AGENT,
                      "Accept": "application/json", "Accept-Encoding": "identity"},
                      method="GET")
        try:
            with self.opener.open(req, timeout=TIMEOUT) as response:
                if response.status != 200 or response.geturl() != url:
                    raise ServiceHeld(source, "unexpected_response")
                if (response.headers.get("Content-Encoding") or "identity").lower() != "identity":
                    raise ServiceHeld(source, "unsupported_encoding")
                media = (response.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                if media != "application/json":
                    raise ServiceHeld(source, "unexpected_media_type")
                raw = response.read(MAX_BYTES + 1)
            return decode(raw)
        except HTTPError as exc:
            raise ServiceHeld(source, "http_" + str(exc.code),
                              retry_after(exc.headers.get("Retry-After"))) from None
        except ServiceHeld:
            raise
        except (URLError, OSError, TimeoutError):
            raise ServiceHeld(source, "network_unavailable") from None
        except (ValueError, TypeError, RecursionError):
            raise ServiceHeld(source, "invalid_response") from None

    def fetch_pair(self, qid, mbid):
        """Fetch raw API entities independently, without granting admission."""
        if not (contract.qid(qid) and contract.mbid(mbid)):
            raise ValueError("Invalid independent artist verification request")
        if self.used:
            raise ValueError("One artist pair per independent verification client")
        self.used = True
        wd = self._read(WD + qid + ".json", "wikidata")
        entities = wd.get("entities")
        if (not isinstance(entities, dict) or set(entities) != {qid}
                or not isinstance(entities[qid], dict)
                or entities[qid].get("id") != qid
                or "missing" in entities[qid]):
            raise ValueError("Unexpected Wikidata entity")
        entity = entities[qid]
        # Check the first direction before querying MusicBrainz at all.
        if contract.claim_values(entity, "P434", "external-id") != {mbid}:
            raise ValueError("Wikidata identity not corroborated")
        mb = self._read(MB + mbid + "?" + urlencode(
            {"inc": "url-rels+genres", "fmt": "json"}), "musicbrainz")
        return entity, mb

    def verify_pair(self, qid, mbid, *, genre_attested):
        if not callable(genre_attested):
            raise ValueError("Invalid genre predicate")
        entity, mb = self.fetch_pair(qid, mbid)
        return contract.verify(entity, mb, expected_qid=qid,
                               expected_mbid=mbid, genre_attested=genre_attested)
