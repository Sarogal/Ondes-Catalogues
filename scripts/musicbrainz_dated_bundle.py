"""Download and independently authenticate one newly discovered dated dump.

A fresh, empty temporary directory and a temporary pinned-key GPG keyring
are supplied by a trusted caller. No private checkout, artist API request,
reservation or publication occurs here. The selected date is corroborated
by the signed manifest's signature time, not inferred from filesystem mtime.
"""
import datetime as dt
from pathlib import Path
import subprocess

from scripts import concert_artist_scope_contract as scope
from scripts import musicbrainz_dated_archive as dated
from scripts import musicbrainz_official_download as transport
from scripts import musicbrainz_artist_dump as dump


def fresh_date(snapshot, today):
    date = dated.snapshot_date(snapshot)
    scope.require(type(today) is dt.date and 0 <= (today-date).days <= dated.MAX_AGE)
    return date


def signed_digest(folder, keyring, *, snapshot, now):
    scope.require(type(now) is int and now >= 0)
    today = dt.datetime.fromtimestamp(now, dt.timezone.utc).date()
    date = fresh_date(snapshot, today)
    folder, keyring = Path(folder).resolve(), Path(keyring).resolve()
    scope.require(folder.is_dir() and keyring.is_dir() and folder != keyring)
    manifest, signature = folder/"SHA256SUMS", folder/"SHA256SUMS.asc"
    for path in (manifest,signature):
        scope.require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= 100000)
    result = subprocess.run(
        ["gpg","--homedir",str(keyring),"--batch","--no-tty",
         "--no-auto-key-retrieve","--status-fd","1","--verify",str(signature),str(manifest)],
        stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30,check=False)
    scope.require(result.returncode == 0 and len(result.stdout) <= 100000)
    status = result.stdout.decode("utf-8")
    sha = dump.signed_manifest_digest(manifest.read_text(encoding="utf-8"),status)
    signatures = [line.split() for line in status.splitlines()
                  if line.startswith("[GNUPG:] VALIDSIG ")]
    scope.require(len(signatures)==1 and len(signatures[0]) in (11,12))
    epoch = int(signatures[0][4])
    signed_on = dt.datetime.fromtimestamp(epoch,dt.timezone.utc).date()
    # Weekly dumps can be signed after generation. Refuse an older signature
    # relabelled as a newer archive, a future signature or a large date gap.
    scope.require(0 <= (signed_on-date).days <= 2 and epoch <= now)
    return sha


def fetch(folder, keyring, *, clock, observe=None):
    """Select once, verify the manifest before the large transfer, recheck after."""
    folder, keyring = Path(folder).resolve(), Path(keyring).resolve()
    scope.require(folder.is_dir() and keyring.is_dir() and folder != keyring
                  and not any(folder.iterdir()))
    now = clock()
    today = dt.datetime.fromtimestamp(now,dt.timezone.utc).date()
    snapshot = dated.discover(today=today)
    scope.require(snapshot is not None)
    date = fresh_date(snapshot,today)
    for name in ("SHA256SUMS","SHA256SUMS.asc"):
        transport.download(folder,name,snapshot=snapshot,observe=observe)
    sha = signed_digest(folder,keyring,snapshot=snapshot,now=clock())
    transport.download(folder,"artist.tar.xz",snapshot=snapshot,observe=observe)
    archive = folder/"artist.tar.xz"
    scope.require(archive.is_file() and not archive.is_symlink()
                  and 0 < archive.stat().st_size <= dump.MAX_COMPRESSED
                  and dump.digest(archive) == sha
                  and signed_digest(folder,keyring,snapshot=snapshot,now=clock()) == sha)
    return {"snapshot":snapshot,"archiveDate":date.isoformat(),"sourceSha256":sha,
            "archiveAuthenticated":True,"eventPublicationAllowed":False}
