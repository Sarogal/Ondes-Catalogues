"""Read-only selection of a fresh dated MusicBrainz JSON dump.

The official HTTPS directory is a discovery source, not a cryptographic
authority. Its links may only identify exact dated directory names. A
selected archive still requires pinned-key signature, actual byte hash,
and matching screening before any qualification. Never follow index links.
"""
import datetime as dt
from html.parser import HTMLParser
import re
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError, URLError

from scripts import concert_artist_scope_contract as scope
from scripts.musicbrainz_official_download import HOSTS

INDEX_PATH = "/pub/musicbrainz/data/json-dumps/"
MAX_INDEX_BYTES = 500000
MAX_AGE = 7
DUMP = re.compile(r"[0-9]{8}-[0-9]{6}")


def snapshot_date(name):
    scope.require(isinstance(name, str) and DUMP.fullmatch(name) is not None)
    moment = dt.datetime.strptime(name, "%Y%m%d-%H%M%S")
    return moment.date()


class Directory(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.names = set()

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        hrefs = [v for k,v in attrs if k == "href"]
        if len(hrefs) != 1 or not isinstance(hrefs[0],str):
            return
        href = hrefs[0]
        if href.endswith("/") and DUMP.fullmatch(href[:-1]):
            try:
                snapshot_date(href[:-1])
            except ValueError:
                return
            self.names.add(href[:-1])


def select(raw, *, today):
    scope.require(type(today) is dt.date and isinstance(raw,bytes)
                  and 0 < len(raw) <= MAX_INDEX_BYTES)
    parser = Directory()
    parser.feed(raw.decode("utf-8"))
    parser.close()
    candidates = [n for n in parser.names
                  if 0 <= (today-snapshot_date(n)).days <= MAX_AGE]
    return max(candidates, default=None)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def discover(*, today, opener=None):
    """Fixed origins only; TLS or unexpected responses fail closed."""
    scope.require(type(today) is dt.date)
    opener = opener if opener is not None else build_opener(ProxyHandler({}), NoRedirect())
    for host in HOSTS:
        url = "https://" + host + INDEX_PATH
        request = Request(url, headers={"User-Agent":"GrossesOndes-MusicArchive/1.0 (https://grosses-ondes.fr/)",
                     "Accept":"text/html","Accept-Encoding":"identity"})
        try:
            with opener.open(request,timeout=20) as response:
                scope.require(response.status == 200 and response.geturl() == url
                    and (response.headers.get("Content-Encoding") or "identity").lower() == "identity"
                    and (response.headers.get("Content-Type") or "").split(";",1)[0].strip().lower() == "text/html")
                raw = response.read(MAX_INDEX_BYTES+1)
        except HTTPError as exc:
            if exc.code in (404,408,429,500,502,503,504):
                continue
            raise ValueError("Official archive index refused") from None
        except (URLError, OSError, TimeoutError):
            # Do not silently downgrade an unidentified TLS/network error.
            raise ValueError("Official archive index unavailable") from None
        candidate = select(raw,today=today)
        if candidate is not None:
            return candidate
    return None
