"""Bounded download from the two reviewed MetaBrainz HTTPS origins.

Transport fallback only. The caller must independently verify the signed
manifest, pinned signing key, archive hash and screening digest. Never
change the dated snapshot, accept redirects or retry a TLS trust failure.
"""
import argparse
import datetime as dt
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import concert_artist_scope_contract as scope

SNAPSHOT = "20261128-001001"
HOSTS = ("data.metabrainz.org", "ftp.musicbrainz.org")
FILES = {"SHA256SUMS": (100000, 60), "SHA256SUMS.asc": (100000, 60),
         "artist.tar.xz": (5*1024**3, 900)}
# Network/transient service errors only. In particular 60/51/77 are not
# allowed: do not fall back after failure to authenticate a TLS certificate.
TRANSPORT_ERRORS = {5, 6, 7, 18, 28, 52, 55, 56}
HTTP_FALLBACK = {"404", "408", "429", "500", "502", "503", "504"}


def download(folder, name, *, snapshot=SNAPSHOT, run=None, observe=None):
    """At most one bounded transfer per reviewed host; no partial output."""
    scope.require(name in FILES and (observe is None or callable(observe)))
    scope.require(isinstance(snapshot, str) and re.fullmatch(r"[0-9]{8}-[0-9]{6}", snapshot))
    dt.datetime.strptime(snapshot, "%Y%m%d-%H%M%S")
    def record(host, code, status):
        if observe is not None:
            observe({"file": name, "host": host, "curlCode": code, "httpStatus": status})
    folder = Path(folder).resolve()
    scope.require(folder.is_dir())
    target = folder / name
    scope.require(not target.exists() and not target.is_symlink())
    maximum, seconds = FILES[name]
    run = subprocess.run if run is None else run
    with tempfile.NamedTemporaryFile(dir=folder, prefix=".download-", delete=False) as handle:
        temp = Path(handle.name)
    try:
        for host in HOSTS:
            temp.write_bytes(b"")
            url = f"https://{host}/pub/musicbrainz/data/json-dumps/{snapshot}/{name}"
            command = ["curl", "--disable", "--fail", "--silent", "--show-error",
                       "--proto", "=https", "--connect-timeout", "15",
                       "--max-time", str(seconds), "--max-filesize", str(maximum),
                       "--output", str(temp), "--write-out", "%{http_code}", url]
            try:
                result = run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, timeout=seconds+5, check=False)
            except subprocess.TimeoutExpired:
                record(host, 28, "000")
                continue
            status = result.stdout.decode("ascii", errors="replace").strip()
            status = status if re.fullmatch(r"[0-9]{3}", status) else "invalid"
            scope.require(type(result.returncode) is int and -255 <= result.returncode <= 255)
            record(host, result.returncode, status)
            if result.returncode == 0:
                scope.require(status == "200" and temp.is_file() and not temp.is_symlink()
                              and 0 < temp.stat().st_size <= maximum)
                scope.require(not target.exists() and not target.is_symlink())
                os.replace(temp, target)
                return host
            scope.require(result.returncode in TRANSPORT_ERRORS
                          or (result.returncode == 22 and status in HTTP_FALLBACK))
        raise ValueError("Both approved MusicBrainz origins unavailable")
    finally:
        temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", required=True, type=Path)
    parser.add_argument("--file", required=True, choices=tuple(FILES))
    args = parser.parse_args()
    try:
        host = download(args.folder, args.file, observe=lambda row: print(
            f"MusicBrainz: {row['file']} {row['host']} curl={row['curlCode']} HTTP={row['httpStatus']}",
            flush=True))
    except (OSError, ValueError, UnicodeError, subprocess.SubprocessError):
        raise SystemExit("MusicBrainz download refused; no complete file accepted") from None
    print(f"MusicBrainz: {args.file} downloaded from {host}; signature/hash not yet verified")


if __name__ == "__main__":
    main()
