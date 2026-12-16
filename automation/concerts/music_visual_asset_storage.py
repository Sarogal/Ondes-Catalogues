"""One private Git asset per qualified reference; local preparation only.

The caller supplies freshly authenticated, serialized private and public
inputs. No commits, pushes, credentials, public files or publication authority.
The private checkout's remote and pinned main are checked before any write.
"""
import base64
import hashlib
from pathlib import Path

import music_visual_asset_intake as intake
from scripts import musicbrainz_match_storage as private
from scripts import music_publisher_registry_git as git_store

SCHEMA = "grossesondes.music.private-logo-asset.v1"
PREFIX = "automation/concerts/intake/music-logo-asset-"
MAX_PAYLOAD = 9 * 1024 * 1024


def _require(ok):
    if not ok:
        raise ValueError("Invalid private logo asset storage")


def asset_path(reference):
    # Stable per typed identity and exact source/image URL, not a user path
    # or a filename supplied by an external site.
    identity = [reference[k] for k in (
        "artistSource", "artistReference", "sourceKind", "sourcePage", "imageUrl")]
    key = hashlib.sha256(git_store.encode(identity)).hexdigest()
    return PREFIX + key + ".json"


def _committed(repo, base, path):
    row = git_store.git(repo, "ls-tree", "-z", base, "--", path)
    if not row:
        return None
    _require(row.endswith(b"\x00") and row.count(b"\x00") == 1)
    meta, name = row[:-1].split(b"\t", 1)
    mode, kind, oid = meta.decode("ascii").split()
    _require(mode == "100644" and kind == "blob" and name.decode() == path
             and git_store.SHA.fullmatch(oid))
    size = int(git_store.git(repo, "cat-file", "-s", oid))
    _require(0 < size <= MAX_PAYLOAD)
    data = git_store.git(repo, "cat-file", "blob", oid)
    _require(len(data) == size)
    return data


def _target(repo, path, previous):
    target = repo / path
    for part in reversed(target.parents):
        if part != repo and repo in part.parents:
            _require(part.is_dir() and not part.is_symlink())
    _require(not target.is_symlink())
    if previous is None:
        _require(not target.exists())
    else:
        _require(target.is_file() and target.stat().st_size == len(previous)
                 and target.read_bytes() == previous)
    return target


def _decode(raw):
    _require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_PAYLOAD)
    doc = git_store.decode(raw)
    _require(isinstance(doc, dict) and set(doc) == {
        "schema", "record", "bodyBase64", "publicationAllowed",
        "eventPublicationAllowed"} and doc["schema"] == SCHEMA
        and doc["publicationAllowed"] is False
        and doc["eventPublicationAllowed"] is False)
    record = doc["record"]
    _require(isinstance(record, dict) and record.get("schema") == intake.SCHEMA
             and record.get("publicationAllowed") is False
             and record.get("eventPublicationAllowed") is False
             and record.get("recognitionAllowed") is False
             and record.get("reviewOnly") is True
             and record.get("rightsClearedByIntake") is False
             and record.get("artistIdentityVerified") is False)
    _require(isinstance(doc["bodyBase64"], str))
    body = base64.b64decode(doc["bodyBase64"], validate=True)
    _require(base64.b64encode(body).decode("ascii") == doc["bodyBase64"]
             and 0 < len(body) <= intake.raster.MAX_BYTES
             and type(record.get("byteCount")) is int
             and record["byteCount"] == len(body)
             and record.get("mime") in (*intake.raster.FORMATS, intake.SVG_MIME))
    intake.raster._validate(record["fingerprint"])
    if record["mime"] == intake.SVG_MIME:
        _require(len(body) <= intake.svg.MAX_BYTES
                 and record.get("rendererProfile") == "go-svg-simple-rsvg-v1"
                 and record.get("sourceSha256") == hashlib.sha256(body).hexdigest())
    else:
        _require("sourceSha256" not in record and "rendererProfile" not in record
                 and hashlib.sha256(body).hexdigest() == record["fingerprint"]["sha256"])
    return record, body


def prepare(repo, base, encyclopedia, official, batch, admissions, *,
            today, reference, actual_url, mime, body, private_use_authorized,
            names=None, mode="preview"):
    """Prepare a single atomic private file; verify original bytes on readback.

    Only explicit write mode changes a clean private checkout. The caller
    owns commit/push and conflict handling. A stale historical asset never
    authorizes current use: re-binding always rebuilds current musical scope.
    """
    _require(mode in ("preview", "write"))
    repo = Path(repo).resolve()
    private.check_checkout(repo, base)
    record = intake.bind(encyclopedia, official, batch, admissions, today=today,
                         reference=reference, actual_url=actual_url, mime=mime,
                         body=body, private_use_authorized=private_use_authorized,
                         names=names)
    path = asset_path(reference)
    previous = _committed(repo, base, path)
    target = _target(repo, path, previous)
    if previous is None:
        _require(not git_store.git(repo, "log", "--first-parent", "-1",
                                  "--format=%H", base, "--", path).strip())
    else:
        old, old_body = _decode(previous)
        _require(asset_path(old["reference"]) == path)
        if old_body == body and old["mime"] == mime:
            # Do not rewrite an unchanged acquisition merely to update its
            # date; current admission and reference have already been checked.
            _require(old["fingerprint"] == record["fingerprint"])
            return {"changed": False, "written": False,
                    "eventPublicationAllowed": False}
    payload = git_store.encode({
        "schema": SCHEMA, "record": record,
        "bodyBase64": base64.b64encode(body).decode("ascii"),
        "publicationAllowed": False, "eventPublicationAllowed": False})
    _require(len(payload) <= MAX_PAYLOAD and _decode(payload) == (record, body))
    private.check_checkout(repo, base)
    _target(repo, path, previous)
    if mode == "write":
        private.write_atomic(target, payload)
        _require(target.read_bytes() == payload)
    return {"changed": True, "written": mode == "write",
            "eventPublicationAllowed": False}


def load_active(repo, base, encyclopedia, official, batch, admissions, *,
                today, reference, private_use_authorized, names=None):
    """Read only a committed asset and recheck the current exact reference."""
    repo = Path(repo).resolve()
    private.check_checkout(repo, base)
    path = asset_path(reference)
    raw = _committed(repo, base, path)
    if raw is None:
        return None
    old, body = _decode(raw)
    _require(asset_path(old["reference"]) == path)
    record = intake.bind(encyclopedia, official, batch, admissions, today=today,
                         reference=reference, actual_url=reference["imageUrl"],
                         mime=old["mime"], body=body,
                         private_use_authorized=private_use_authorized, names=names)
    _require(old["fingerprint"] == record["fingerprint"])
    return record, body
