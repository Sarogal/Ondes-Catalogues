"""One bounded HTTPS roster observation, not an admission or production lane.

The scheduler must reserve a durable network slot before invoking collect(),
and persist any ServiceHeld backoff. No retries, profile/image requests,
private-memory writes or production activation happen here.
"""
import datetime as dt
import http.client
from pathlib import Path
import ssl
import sys
from urllib.parse import urlsplit

from scripts import music_booking_roster_discovery as discovery
from scripts import music_booking_roster_html as reader
from scripts.music_international_admission_client import ServiceHeld, retry_after

_AUTOMATION_DIR = str(Path(__file__).resolve().parents[1] / "festival-automation")
if _AUTOMATION_DIR not in sys.path:
    sys.path.insert(0, _AUTOMATION_DIR)
from dns_pinned_https import DNSPinnedHTTPSConnection, MAX_HTML, safe_public_url
from ondes_robots_policy import excluded_source

SOURCE = "necrofury_roster"
TIMEOUT = 15


class Client:
    """Single-use transport. Only the reviewed roster URL can be requested."""

    def __init__(self):
        self._used = False

    def collect(self, *, today, name_index):
        if self._used:
            raise ValueError("Roster observation already attempted")
        if type(today) is not dt.date or not callable(getattr(name_index, "lookup", None)):
            raise ValueError("Invalid roster observation context")
        self._used = True
        url = discovery.ROSTER_URL
        if safe_public_url(url) != url or excluded_source(url):
            raise ServiceHeld(SOURCE, "source_excluded")
        parts = urlsplit(url)
        conn = None
        try:
            conn = DNSPinnedHTTPSConnection(
                parts.hostname, port=443, timeout=TIMEOUT,
                context=ssl.create_default_context())
            conn.request("GET", parts.path, headers={
                "User-Agent": "GrossesOndes-MusicRoster/1.0 (https://grosses-ondes.fr/)",
                "Accept": "text/html",
                "Accept-Encoding": "identity",
            })
            response = conn.getresponse()
            if response.status != 200:
                raise ServiceHeld(SOURCE, "http_" + str(response.status),
                                  retry_after(response.getheader("Retry-After")))
            if (response.getheader("Content-Encoding") or "identity").lower() != "identity":
                raise ServiceHeld(SOURCE, "unsupported_encoding")
            media = (response.getheader("Content-Type") or "").split(";")
            if media[0].strip().lower() not in ("text/html", "application/xhtml+xml"):
                raise ServiceHeld(SOURCE, "unexpected_media_type")
            for param in media[1:]:
                key, sep, value = param.partition("=")
                if key.strip().lower() == "charset" and (
                        not sep or value.strip().strip('"').lower() not in ("utf-8", "utf8")):
                    raise ServiceHeld(SOURCE, "unsupported_charset")
            length = response.getheader("Content-Length")
            if length is not None and (
                    not length.isascii() or not length.isdecimal()
                    or len(length) > 10 or int(length) > MAX_HTML):
                raise ServiceHeld(SOURCE, "body_limit")
            raw = response.read(MAX_HTML + 1)
            if len(raw) > MAX_HTML:
                raise ServiceHeld(SOURCE, "body_limit")
            if length is not None and len(raw) != int(length):
                raise ServiceHeld(SOURCE, "incomplete_body")
            html = raw.decode("utf-8", errors="strict")
        except ServiceHeld:
            raise
        except (OSError, http.client.HTTPException, ValueError):
            raise ServiceHeld(SOURCE, "transport_or_encoding_failure") from None
        finally:
            if conn is not None:
                conn.close()
        # The parser can reject malformed content; never return a partial plan.
        try:
            return reader.preview_html(html, source_url=url, observed_on=today,
                                       today=today, name_index=name_index)
        except (ValueError, UnicodeError):
            raise ServiceHeld(SOURCE, "invalid_roster_or_index") from None
