"""Local owner-only preparation of an independent production Ed25519 identity.

No GitHub mutation, environment provisioning, signing or publication.
The encrypted backup must be stored outside Git, with its password separately.
"""
import argparse
import base64
import getpass
import json
import os
import subprocess
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding, PrivateFormat, PublicFormat, BestAvailableEncryption, load_pem_private_key,
)
from radio_daily_v9_generator import digest
from radio_production_trust import validate_public_pin


def prepare_material(password, *, key=None):
    if not isinstance(password, bytes) or len(password) < 24:
        raise ValueError("use a unique backup passphrase of at least 24 UTF-8 bytes")
    key = Ed25519PrivateKey.generate() if key is None else key
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("Ed25519 key required")
    raw = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    public = base64.b64encode(raw).decode("ascii")
    kid = "radio-prod-" + digest(raw)[:24]
    fingerprint = validate_public_pin(public, kid)
    encrypted = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8,
                                  BestAvailableEncryption(password))
    recovered = load_pem_private_key(encrypted, password=password)
    if recovered.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw) != raw:
        raise ValueError("encrypted backup failed recovery")
    return encrypted, {"key_id":kid, "public_key_base64":public,
                       "public_key_sha256":fingerprint,
                       "production_enabled":False, "publication_allowed":False}


def ensure_backup_destination(path):
    path = Path(path)
    if not path.is_absolute() or path.suffix.lower() != ".pem" or path.exists() or path.is_symlink():
        raise ValueError("new absolute .pem backup path required")
    parent = path.parent.resolve(strict=True)
    if not parent.is_dir():
        raise ValueError("existing private backup directory required")
    for directory in (parent, *parent.parents):
        if (directory/".git").exists() or (directory/"HEAD").is_file() and (directory/"objects").is_dir():
            raise ValueError("backup must be outside any Git worktree or bare repository")
    if os.name != "nt" and parent.stat().st_mode & 0o077:
        raise ValueError("backup directory must be private (mode 0700)")
    return parent/path.name


def save_new_backup(path, data):
    path = ensure_backup_destination(path)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os,"O_NOFOLLOW",0), 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if path.read_bytes() != data:
        raise ValueError("backup readback failed")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--backup", type=Path, required=True)
    p.add_argument("--prepare-production-key", action="store_true", required=True)
    a = p.parse_args()
    if os.environ.get("GITHUB_ACTIONS") or os.environ.get("CI"):
        raise ValueError("local owner workstation required")
    # Verify authenticated repository owner, without exposing CLI credentials.
    def gh(*args):
        result = subprocess.run(["gh",*args], capture_output=True, check=False, timeout=30)
        if result.returncode:
            raise ValueError("GitHub CLI owner preflight failed")
        return json.loads(result.stdout)
    user = gh("api","user")
    repo = gh("api","repos/Sarogal/Ondes-Catalogues")
    if user["login"].lower() != "sarogal" or repo["id"] != 1438875064 or not repo.get("permissions",{}).get("admin"):
        raise ValueError("expected repository owner/admin required")
    variables = gh("api","repos/Sarogal/Ondes-Catalogues/actions/variables?per_page=100")
    if variables.get("total_count",0) > len(variables["variables"]):
        raise ValueError("incomplete variable inventory")
    if any(v["name"].startswith("RADIO_PROD_") for v in variables["variables"]):
        raise ValueError("existing production configuration; refuse duplicate identity")
    path = ensure_backup_destination(a.backup)
    if not os.isatty(0):
        raise ValueError("interactive terminal required for password")
    print("Use a private, non-synced backup directory. On Windows verify its ACL yourself.")
    password = getpass.getpass("New unique backup passphrase: ").encode("utf-8")
    if password != getpass.getpass("Repeat passphrase: ").encode("utf-8"):
        raise ValueError("passphrases differ")
    encrypted, pin = prepare_material(password)
    save_new_backup(path, encrypted)
    # Only public values leave the private backup process.
    print(json.dumps(pin,indent=2))
    print("Encrypted backup saved; keep passphrase separately. No GitHub mutation or publication.")


if __name__ == "__main__":
    main()
