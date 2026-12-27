"""Opt-in runner wiring for the authenticated Concerts Publisher.

No production dispatch, private write, push, directory lookup or new
collection budget. A private revision change stops the existing run.
"""
import argparse
import base64
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys

from scripts import music_publisher_registry_git as storage
from scripts import musicbrainz_match_storage as match
from scripts import music_wikidata_remote_lease as remote
from scripts.concert_artist_scope_contract import require

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://github.com/Sarogal/GrossesOndes.git"
PATHS = ("automation/concerts/approved.json",
         "automation/concerts/intake/music-single-source-admissions.json")
STAGES = frozenset({"authorization", "runner_workspace", "private_clone",
                    "private_sparse", "private_checkout", "publisher_cli",
                    "receipt", "private_checkout_check", "private_remote_check"})


@contextmanager
def stage(name):
    """Preserve the original exception but attach a fixed, non-private stage."""
    try:
        yield
    except Exception as exc:
        exc.publisher_stage = name
        raise


def diagnostic(exc):
    name = getattr(exc, "publisher_stage", None)
    if name not in STAGES:
        name = "unknown"
    if isinstance(exc, subprocess.TimeoutExpired):
        kind = "timeout"
    elif isinstance(exc, subprocess.CalledProcessError):
        kind = "subprocess_failed"
    elif isinstance(exc, OSError):
        kind = "os_error"
    elif isinstance(exc, ValueError):
        kind = "validation_refused"
    else:
        kind = "unexpected_error"
    return f"MUSIC_PUBLISHER_DIAG={name}:{kind}"


def authorized_environment():
    token = os.environ.get("GROSSES_ONDES_INTAKE_READ_TOKEN", "")
    require(os.environ.get("CLOUD_ENABLED") == "enabled"
            and os.environ.get("GROSSES_ONDES_CONCERTS_MUSIC_PUBLISH") == "enabled"
            and bool(token.strip()))
    # Scope authorization to the private repository; never put the token in
    # a URL, command argument, persistent Git config or workflow log.
    header = base64.b64encode(("x-access-token:" + token).encode()).decode()
    env = dict(os.environ, GIT_CONFIG_COUNT="1",
               GIT_CONFIG_KEY_0="http." + ORIGIN + ".extraheader",
               GIT_CONFIG_VALUE_0="AUTHORIZATION: basic " + header,
               GIT_TERMINAL_PROMPT="0")
    return env


def paths():
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    job = temp / "grossesondes-music-publisher"
    require(not job.is_symlink() and not job.is_relative_to(ROOT))
    return job, job / "private", job / "report"


def run(args, cwd, env):
    # Do not expose private paths, Git diagnostics or approval data.
    subprocess.run(args, cwd=cwd, env=env, check=True,
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)


def prepare():
    with stage("authorization"):
        env = authorized_environment()
    with stage("runner_workspace"):
        job, private, report = paths()
        job.mkdir(mode=0o700)  # No reuse of an old receipt or checkout.
    with stage("private_clone"):
        run(["git", "clone", "--filter=blob:none", "--no-checkout", "--no-tags",
             "--single-branch", "--branch", "main", ORIGIN, str(private)], job, env)
    with stage("private_sparse"):
        run(["git", "sparse-checkout", "set", "--no-cone", "--",
             *("/" + p for p in PATHS)], private, env)
    with stage("private_checkout"):
        run(["git", "checkout", "main"], private, env)
    with stage("publisher_cli"):
        run([sys.executable, "scripts/concerts_cloud_sync.py", "--mode", "publish",
             "--music-private-checkout", str(private), "--authorize-music-publish",
             "--output", str(report)], ROOT, env)


def verify_receipt(report, checked_base):
    require(storage.SHA.fullmatch(checked_base) is not None
            and report.is_file() and not report.is_symlink()
            and report.stat().st_size <= storage.MAX_BYTES)
    receipt = storage.decode(report.read_bytes())
    require(isinstance(receipt, dict)
            and receipt.get("mode") == "publish"
            and receipt.get("encyclopediaPublicationAuthorized") is True
            and receipt.get("encyclopediaPreview") is False
            and receipt.get("musicSnapshotPublicBase") == checked_base)
    private_base = receipt.get("musicSnapshotPrivateBase")
    require(isinstance(private_base, str) and storage.SHA.fullmatch(private_base))
    return private_base


def before_push(checked_base):
    with stage("authorization"):
        env = authorized_environment()
    with stage("runner_workspace"):
        job, private, report = paths()
        require(job.is_dir() and private.is_dir() and not private.is_symlink()
                and report.is_dir() and not report.is_symlink())
    with stage("receipt"):
        base = verify_receipt(report / "rapport.json", checked_base)
    # This process is disposable; only the private scoped auth is needed
    # by the existing read-only Git helpers. No credential persistence.
    os.environ.update(env)
    with stage("private_checkout_check"):
        match.check_checkout(private, base)
    with stage("private_remote_check"):
        require(remote.remote_head(private) == base)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "before-push"))
    parser.add_argument("--checked-base")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.phase == "prepare":
            prepare()
        else:
            before_push(args.checked_base or "")
    except Exception as exc:
        print("::error::" + diagnostic(exc), file=sys.stderr)
        print("::error::Publication musicale authentifiée refusée ; attendre le prochain passage.",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
