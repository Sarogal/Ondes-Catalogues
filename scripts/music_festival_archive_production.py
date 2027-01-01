"""Scheduled private archive capture; no admission or public writes.

The production workflow owns both existing intake/publication locks. A
checkpoint must be remotely committed and read back before a bounded child
can perform a first-party fetch. A failed/interrupted run is not retried.
"""
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from scripts import music_festival_archive_engine as engine
from scripts import music_publisher_registry_git as store
from scripts import musicbrainz_match_storage as match

TARGET = "automation/concerts/intake/music-festival-archive-research.json"
MAX_STATE = 16_000_000
PUBLIC_ORIGINS = {"https://github.com/Sarogal/Ondes-Catalogues",
                  "https://github.com/Sarogal/Ondes-Catalogues.git"}
# Summer Breeze's host already has a protected announcement consumer.
# Party.San and Alcatraz join the protected discovery pilot, not admission authority.
# Alcatraz consumes the same shared global page/day reservation as every origin.
ACTIVE_ADAPTERS = {"graspop-history", "party-san-history", "alcatraz-history"}


def utc_day():
    return dt.datetime.now(dt.timezone.utc).date()


def remote(repo):
    value = store.git(repo, "ls-remote", "--exit-code", "origin", "refs/heads/main").decode().split()
    engine.require(len(value) == 2 and store.SHA.fullmatch(value[0])
                   and value[1] == "refs/heads/main")
    return value[0]


def check_public(repo, base):
    engine.require(store.git(repo, "remote", "get-url", "origin").decode().strip() in PUBLIC_ORIGINS)
    store.pinned_main(repo, base)
    engine.require(not store.git(repo, "status", "--porcelain", "--untracked-files=all").strip()
                   and remote(repo) == base)


def read_raw(repo, base):
    row = store.git(repo, "ls-tree", "-z", base, "--", TARGET)
    if not row:
        # A missing initial state is permitted; deletion is not a reset.
        engine.require(not store.git(repo, "log", "--first-parent", "--full-history",
                                     "--no-renames", "-1", "--format=%H", base, "--", TARGET).strip())
        return None
    engine.require(row.endswith(b"\x00") and row.count(b"\x00") == 1)
    meta, name = row[:-1].split(b"\t", 1)
    mode, kind, oid = meta.decode().split()
    engine.require(mode == "100644" and kind == "blob" and name.decode() == TARGET
                   and store.SHA.fullmatch(oid))
    size = int(store.git(repo, "cat-file", "-s", oid))
    engine.require(0 < size <= MAX_STATE)
    raw = store.git(repo, "cat-file", "blob", oid)
    engine.require(len(raw) == size)
    return raw


def path_at(repo, raw):
    target = repo / TARGET
    for parent in target.parents:
        if parent == repo:
            break
        engine.require(parent.is_dir() and not parent.is_symlink())
    engine.require(not target.is_symlink())
    if raw is None:
        engine.require(not target.exists())
    else:
        engine.require(target.is_file() and target.stat().st_size == len(raw)
                       and target.read_bytes() == raw)
    return target


def committed(repo, base):
    match.check_checkout(repo, base)
    engine.require(remote(repo) == base)
    raw = read_raw(repo, base)
    path_at(repo, raw)
    return raw


def persist(repo, base, old, updated):
    engine.require(committed(repo, base) == old)
    raw = store.encode(updated)
    engine.require(0 < len(raw) <= MAX_STATE and raw != old)
    target = path_at(repo, old)
    match.write_atomic(target, raw)
    status = ("?? " if old is None else " M ") + TARGET + "\n"
    engine.require(store.git(repo, "status", "--porcelain", "--untracked-files=all").decode() == status)
    store.git(repo, "add", "--sparse", "--", TARGET)
    expected = ("A" if old is None else "M") + "\t" + TARGET + "\n"
    engine.require(store.git(repo, "diff", "--cached", "--name-status").decode() == expected)
    store.git(repo, "commit", "-m", "data(music): checkpoint privé des archives de festivals")
    head = store.git(repo, "rev-parse", "HEAD").decode().strip()
    engine.require(store.git(repo, "rev-list", "--parents", "-n", "1", head).decode().split() == [head, base]
                   and store.git(repo, "diff", "--name-status", base, head).decode() == expected
                   and remote(repo) == base)
    store.git(repo, "push", "origin", head + ":refs/heads/main")
    store.git(repo, "fetch", "--no-tags", "origin", "refs/heads/main:refs/remotes/origin/main")
    engine.require(committed(repo, head) == raw)
    return head, raw


def config_for_production(config):
    # Keep the candidate inventory intact; only approved non-overlapping
    # adapters may access the network until the existing host budgets merge.
    return dict(config, festivals=[dict(row, adapter=row["adapter"]
        if row["adapter"] in ACTIVE_ADAPTERS else None) for row in config["festivals"]])


def fetch_child(public, url):
    # No private checkout path, state, or Git auth in the receiver's inputs.
    with tempfile.TemporaryDirectory(prefix="go-archive-fetch-") as directory:
        path = Path(directory) / "document.html"
        env = {"PATH": os.defpath, "HOME": directory, "LC_ALL": "C.UTF-8",
               "PYTHONDONTWRITEBYTECODE": "1", "GIT_CONFIG_NOSYSTEM": "1"}
        result = subprocess.run([sys.executable, "-m", "scripts.music_festival_archive_production",
                                 "--fetch", url, str(path)], cwd=public, env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=120, check=False)
        if result.returncode:
            # Only a fixed numeric vocabulary is accepted from the child.
            index = result.returncode - 40
            code = (engine.TRANSPORT_HOLD_CODES[index]
                    if 0 <= index < len(engine.TRANSPORT_HOLD_CODES) else
                    "unclassified_fetch_hold")
            raise engine.ArchiveTransportHeld(code)
        engine.require(path.is_file() and not path.is_symlink()
                       and 0 < path.stat().st_size <= engine.MAX_HTML)
        return path.read_text(encoding="utf-8")


def child(url, output):
    engine.require(any(url == engine.ADAPTERS[a][0] or engine.edition_year(a, url) is not None
                       for a in ACTIVE_ADAPTERS))
    engine.require(not output.exists() and not output.is_symlink())
    sys.path.insert(0, str(engine.ROOT / "automation/concerts"))
    from source_evidence_probe import FetchHeld, safe_fetch
    try:
        document = safe_fetch(url, {})
    except FetchHeld as exc:
        # Never pass exception messages, URLs, response bodies or credentials.
        code = engine.ArchiveTransportHeld(exc.code).code
        raise SystemExit(40 + engine.TRANSPORT_HOLD_CODES.index(code)) from None
    engine.require(isinstance(document, str) and 0 < len(document.encode("utf-8")) <= engine.MAX_HTML)
    output.write_text(document, encoding="utf-8")


def run(public, public_base, private, private_base, *, clock=utc_day, transport=fetch_child):
    public, private = Path(public).resolve(), Path(private).resolve()
    engine.require(public != private and not public.is_relative_to(private)
                   and not private.is_relative_to(public))
    today = clock()
    check_public(public, public_base)
    raw = committed(private, private_base)
    prior = engine.empty() if raw is None else store.decode(raw)
    config = config_for_production(store.decode(store.git(public, "show", public_base + ":" + engine.REGISTRY)))
    history = store.decode(store.git(public, "show", public_base + ":" + engine.HISTORY))
    # Resolve the current committed membership once before collection.
    from scripts.music_targeted_admission_plan import committed_archive
    archive = committed_archive(public, public_base)
    head = private_base
    writes = 0
    checkpoints = 0

    def checkpoint(state):
        nonlocal head, raw, writes, checkpoints
        engine.require(clock() == today)
        check_public(public, public_base)
        checkpoints += 1
        if raw is not None and store.decode(raw) == state:
            engine.require(committed(private, head) == raw)
            return
        head, raw = persist(private, head, raw, state)
        writes += 1

    def fetch(url):
        engine.require(writes == 1 and clock() == today)
        check_public(public, public_base)
        engine.require(committed(private, head) == raw)
        try:
            return transport(public, url)
        except subprocess.TimeoutExpired:
            raise TimeoutError("Archive transport timed out") from None

    state, report = engine.cycle(config, history, prior, today=today, fetch=fetch,
                                 limit=1, checkpoint=checkpoint, archive=archive,
                                 daily_total_limit=1)
    requests = report["requestsAttempted"]
    engine.require((requests == 0 and writes == checkpoints == 0) or
                   (requests == 1 and checkpoints == 2 and 1 <= writes <= 2))
    check_public(public, public_base)
    engine.require(committed(private, head) == raw)
    if writes:
        engine.require(store.decode(raw) == state)
    plan = engine.review_plan(state, config, history, archive, today=today)
    return dict(report, committedCheckpoints=writes, reviewCounts=plan["counts"],
                privatePersistenceVerified=bool(writes), sourceCommit=public_base,
                distinctObservedReferences=len({row["reference"] for row in plan["observations"]}),
                **plan["currentSummary"])


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--fetch":
        child(sys.argv[2], Path(sys.argv[3]))
        return
    engine.require(len(sys.argv) == 5)
    print(json.dumps(run(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), sys.argv[4]),
                     sort_keys=True))


if __name__ == "__main__":
    main()
