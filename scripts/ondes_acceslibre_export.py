"""Shared national Acceslibre transport and streaming CSV reader.

Read-only infrastructure: no application-specific matching or approval.
"""
import csv
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener

RESOURCE = "https://www.data.gouv.fr/api/1/datasets/r/5b0f44f2-e6ea-4a58-874d-6fe364b40342"
# Fixed transport providers for one national public dataset, not venue hosts.
EXPORT_HOSTS = frozenset(("www.data.gouv.fr", "data.gouv.fr", "static.data.gouv.fr",
                          "acceslibre.beta.gouv.fr", "acceslibre.gouv.fr", "acceslibre.info"))
MAX_BYTES = 300_000_000
MAX_FIELD = 262_144
COLUMNS = frozenset(("id", "name", "commune", "code_insee", "postal_code",
                     "numero", "voie", "latitude", "longitude", "site_internet"))


def _trusted_export(url):
    try:
        u = urlsplit(url)
        return (u.scheme == "https" and u.hostname in EXPORT_HOSTS
                and u.port in (None, 443) and not u.username and not u.password
                and not u.fragment)
    except (ValueError, TypeError):
        return False


class ExportRedirect(HTTPRedirectHandler):
    max_redirections = 4
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _trusted_export(newurl):
            raise ValueError("untrusted_export_redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(path, *, opener=None):
    """Fetch the single official resource, never URLs found inside its rows."""
    opener = opener or build_opener(ExportRedirect()).open
    request = Request(RESOURCE, headers={
        "Accept": "text/csv,application/octet-stream",
        "Accept-Encoding": "identity", "User-Agent": "PtitesOndesAcceslibreResearch/1.0"})
    with opener(request, timeout=45) as response:
        if response.status != 200 or not _trusted_export(response.geturl()):
            raise ValueError("untrusted_export_response")
        size = response.getheader("Content-Length")
        if size is not None and (not size.isdigit() or int(size) > MAX_BYTES):
            raise ValueError("oversized_export")
        if (response.getheader("Content-Encoding") or "identity").lower() != "identity":
            raise ValueError("unexpected_export_encoding")
        received = 0
        with Path(path).open("xb") as out:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                received += len(chunk)
                if received > MAX_BYTES:
                    raise ValueError("oversized_export")
                out.write(chunk)
        if received == 0 or (size is not None and received != int(size)):
            raise ValueError("incomplete_export")


def scan_file(path, consume):
    """Consume the bounded national CSV in one streaming pass."""
    path = Path(path)
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= MAX_BYTES:
        raise ValueError("invalid_export_file")
    csv.field_size_limit(MAX_FIELD)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        sample = stream.read(8192)
        stream.seek(0)
        # The standard is semicolon; official exports can also use comma.
        header = sample.splitlines()[0]
        separator = ";" if ";" in header else ","
        reader = csv.DictReader(stream, delimiter=separator, strict=True)
        fields = reader.fieldnames or []
        if not COLUMNS.issubset(fields) or len(fields) != len(set(fields)):
            raise ValueError("unexpected_acceslibre_schema")
        return consume(reader)


