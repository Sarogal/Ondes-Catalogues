"""Private batch and shared gate: one atomic reservation, one atomic result.

Inactive until the common orchestration is deployed. The caller must run
GnuPG verification with the pinned MusicBrainz key, a trusted dated download
and private temporary storage before passing archive_date and expected_sha.
This module checks actual bytes; it does not certify the caller's signature
verification or archive date. Optional explicitly enabled same-lot CC0 admissions; never an event catalogue write.
"""
import argparse
import copy
import datetime as dt
import os
from pathlib import Path
import sys
import tempfile
import time

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as git_store
from scripts import musicbrainz_match_storage as match
from scripts import musicbrainz_batch_pilot_storage as store
from scripts import music_wikidata_shared_gate_storage as shared
from scripts import music_wikidata_shared_gate as gate
from scripts import music_wikidata_remote_lease as remote
from scripts import music_wikidata_lane_preflight as preflight
from scripts import music_wikidata_bounded_process as bounded
from scripts import music_pilot_memory_bootstrap as memories
from scripts import music_bulk_admission as bulk

pilot = store.pilot
scheduler = pilot.scheduler
PATHS = sorted((store.TARGET, shared.TARGET))


def commit_pair(repo, base, old_batch, old_gate, envelope, state):
    """Fixed two-file transaction with non-forced push and readback."""
    store.validate(envelope)
    gate.validate(state)
    match.check_checkout(repo, base)
    scope.require(remote.remote_head(repo) == base
                  and store.committed(repo, base) == old_batch
                  and shared.committed(repo, base) == old_gate)
    batch_target = store.target_at(repo, old_batch)
    gate_target = shared.target_at(repo, old_gate)
    scope.require(old_batch is not None and old_gate is not None)
    a, b = git_store.encode(envelope), git_store.encode(state)
    scope.require(a != old_batch and b != old_gate and len(b) <= shared.MAX_BYTES)
    match.write_atomic(batch_target, a)
    match.write_atomic(gate_target, b)
    diff = "".join("M\t"+p+"\n" for p in PATHS).encode()
    status = "".join(" M "+p+"\n" for p in PATHS).encode()
    scope.require(git_store.git(repo, "status", "--porcelain", "--untracked-files=all") == status)
    git_store.git(repo, "add", "--sparse", "--", *PATHS)
    scope.require(git_store.git(repo, "diff", "--cached", "--name-status") == diff)
    git_store.git(repo, "commit", "-m", "data(music): transition atomique du lot privé")
    head = git_store.git(repo, "rev-parse", "HEAD").decode().strip()
    scope.require(git_store.SHA.fullmatch(head)
                  and git_store.git(repo, "rev-list", "--parents", "-n", "1", head)
                  .decode().split() == [head, base]
                  and git_store.git(repo, "diff", "--name-status", base, head) == diff
                  and remote.remote_head(repo) == base)
    git_store.git(repo, "push", "origin", head+":refs/heads/main")
    git_store.git(repo, "fetch", "--no-tags", "origin",
                  "refs/heads/main:refs/remotes/origin/main")
    scope.require(remote.remote_head(repo) == head
                  and store.load(repo, head)[0] == envelope
                  and shared.load(repo, head)[0] == state)
    return head


def validate_completion(before, after, ticket, *, archive_date, expected_sha, now):
    store.validate(before)
    store.validate(after)
    old, new = before["pilot"], after["pilot"]
    scope.require(old["reservation"] == ticket and new["reservation"] is None
                  and new["day"] == old["day"] and new["dailyRequests"] == old["dailyRequests"]
                  and new["nextAllowedAt"] >= old["nextAllowedAt"]
                  and set(new["attempts"]) == set(old["attempts"])
                  and all(new["attempts"][k] == v for k,v in old["attempts"].items()
                          if k not in ticket["keys"]))
    day = scheduler.day_for(ticket["reservedAt"]).isoformat()
    scope.require(all(after["reports"].get(k) == v for k,v in before["reports"].items()))
    added = set(after["reports"])-set(before["reports"])
    statuses = {new["attempts"][k]["status"] for k in ticket["keys"]}
    if added:
        scope.require(added == {day} and statuses <= {"qualified", "unconfirmed"})
        report = after["reports"][day]
        scope.require(report["sourceSha256"] == expected_sha == ticket["sourceSha256"]
                      and report["archiveDate"] == archive_date.isoformat()
                      and report["candidatePairs"] == len(ticket["keys"])
                      and {scheduler.pair_key(p["wikidataId"], p["musicbrainzId"])
                           for p in report["privateProofs"]} ==
                          {k for k in ticket["keys"] if new["attempts"][k]["status"] == "qualified"})
        return "completed", report["qualifiedProofCount"]
    scope.require(statuses == {"held"} and new["nextAllowedAt"] >= ticket["reservedAt"]+3600
                  and all(new["attempts"][k]["retryAt"] == new["nextAllowedAt"]
                          for k in ticket["keys"]))
    return "held", 0


class BatchReceipt:
    """One-use receipt constructed only by the originating orchestrator."""
    def __init__(self, repo, base, public, public_base, ticket, lease, archive, archive_date, sha):
        self.repo, self.base, self.public, self.public_base = repo, base, public, public_base
        self.ticket, self.lease = ticket, lease
        self.archive, self.archive_date, self.sha = archive, archive_date, sha
        self.used = False

    def execute(self, *, clock, observe_hold=None, bulk_admissions=False):
        scope.require(not self.used and type(bulk_admissions) is bool)
        self.used = True
        now = clock()
        scope.require(scheduler.day_for(now) == scheduler.day_for(self.ticket["reservedAt"])
                      and self.ticket["reservedAt"] <= now < self.ticket["reservedAt"]+gate.TTL)
        scope.require(remote.remote_head(self.public) == self.public_base
                      and remote.remote_head(self.repo) == self.base)
        envelope, raw = store.load(self.repo, self.base)
        state, gate_raw = shared.load(self.repo, self.base)
        scope.require(envelope["pilot"]["reservation"] == self.ticket
                      and state["reservation"] == self.lease)
        prior_public = prior_single = proposed_public = None
        if bulk_admissions:
            prior_public = preflight.publisher.load(self.public,self.public_base)
            prior_single,_ = memories.single_load(self.repo,self.base)
            scope.require(prior_public["reservation"] is None)
        with tempfile.TemporaryDirectory(prefix="music-batch-") as folder:
            root = Path(folder)
            source, result = root/"reserved.json", root/"result.json"
            source.write_bytes(raw)
            argv = [sys.executable, str(self.public/"scripts/music_wikidata_protected_batch.py"),
                    "--reserved", str(source), "--result", str(result),
                    "--archive", str(self.archive), "--archive-date", self.archive_date.isoformat(),
                    "--sha", self.sha]
            if bulk_admissions:
                bulk_input, bulk_output = root/"bulk-input.json", root/"bulk-output.json"
                bulk_input.write_bytes(git_store.encode({"public":prior_public,"single":prior_single}))
                argv.extend(["--bulk-input",str(bulk_input),"--bulk-output",str(bulk_output)])
            env = {"PATH": os.defpath, "HOME": folder, "LC_ALL": "C.UTF-8",
                   "PYTHONDONTWRITEBYTECODE": "1", "GIT_CONFIG_NOSYSTEM": "1"}
            with tempfile.TemporaryFile(dir=root) as output:
                seconds = bounded.budget("batch_qualification", remaining=
                    self.lease["reservedAt"]+gate.TTL-clock())
                bounded.run(argv, cwd=self.public, output=output, timeout=seconds, env=env)
                output.seek(0)
                diagnostic = output.read(256)
            scope.require(result.is_file() and not result.is_symlink()
                          and 0 < result.stat().st_size <= match.MAX_BYTES)
            updated = git_store.decode(result.read_bytes())
            if bulk_admissions:
                scope.require(bulk_output.is_file() and not bulk_output.is_symlink()
                              and 0 < bulk_output.stat().st_size <= git_store.MAX_BYTES)
                proposed_public = git_store.decode(bulk_output.read_bytes())
        now = clock()
        scope.require(now < self.lease["reservedAt"]+gate.TTL
                      and scheduler.day_for(now) == scheduler.day_for(self.ticket["reservedAt"]))
        status, count = validate_completion(envelope, updated, self.ticket,
                            archive_date=self.archive_date, expected_sha=self.sha, now=now)
        # Reapply the complete observed delay from the actual completion time.
        retry = max(0, updated["pilot"]["nextAllowedAt"]-self.ticket["reservedAt"])
        finished = gate.finish(state, self.lease, now=now, retry_after=retry)
        scope.require(remote.remote_head(self.public) == self.public_base)
        public_head = self.public_base
        metrics = {}
        if bulk_admissions:
            # Same-day report from this worker, not a prior private proof.
            report = updated["reports"][scheduler.day_for(now).isoformat()] if status == "completed" else None
            additions = bulk.validate_transition(prior_public, proposed_public, prior_single,
                             self.ticket, report, today=scheduler.day_for(now))
            metrics["durableAdmissionsAdded"] = additions
            scope.require(remote.remote_head(self.repo) == self.base
                          and remote.remote_head(self.public) == self.public_base)
            if additions:
                from scripts.music_wikidata_protected_reciprocal import commit_public
                # Commit public admissions FIRST while the private lease is
                # still held. A crash never replays the old reservation.
                preflight.publisher.write(self.public,self.public_base,proposed_public)
                public_head = commit_public(self.public,self.public_base,proposed_public)
        scope.require(remote.remote_head(self.public) == public_head)
        commit_pair(self.repo, self.base, raw, gate_raw, updated, finished)
        scope.require(remote.remote_head(self.public) == public_head)
        if status == "held" and observe_hold is not None:
            allowed = {("hold_reason="+reason+"\n").encode(): reason
                       for reason in pilot.batch.HOLD_REASONS}
            observe_hold(allowed.get(diagnostic, "diagnostic_unavailable"))
        return {"status": status, "candidateCount": len(self.ticket["keys"]),
                "qualifiedProofCount": count, "eventPublicationAllowed": False, **metrics}


def acquire(public_repo, public_base, private_repo, private_base, *,
            archive, archive_date, expected_sha, clock):
    """No reservation until the signed archive's expected bytes are checked."""
    public, repo = Path(public_repo).resolve(), Path(private_repo).resolve()
    archive = Path(archive).resolve()
    scope.require(type(archive_date) is dt.date and pilot.history.digest(expected_sha)
                  and pilot.dump.digest(archive) == expected_sha)
    now = clock()
    scope.require(dt.timedelta(0) <= scheduler.day_for(now)-archive_date <= pilot.batch.MAX_ARCHIVE_AGE)
    report = preflight.committed_report(public, public_base, repo, private_base, now=now)
    if preflight.decision(report, "batch_qualification", now=now)["status"] != "would_acquire":
        return None
    envelope, raw = store.load(repo, private_base)
    state, gate_raw = shared.load(repo, private_base)
    reciprocal = preflight.publisher.load(public, public_base)
    single, _ = memories.single_load(repo, private_base)
    memory = match.committed_bytes(repo, private_base, match.GENRE_TARGET)
    checkpoint = match.committed_bytes(repo, private_base, match.SOURCE)
    scope.require(memory is not None and checkpoint is not None)
    intake = match.committed_bytes(repo, private_base, match.INTAKE_REGISTRY)
    updated, ticket = pilot.reserve(envelope["pilot"], git_store.decode(memory),
                         git_store.decode(checkpoint), reciprocal, single,
                         now=now, expected_sha=expected_sha,
                         intake=git_store.decode(intake) if intake is not None else None)
    if ticket is None:
        return None
    gate_state, lease = gate.reserve(state, "batch_qualification", now=now,
                                      external_hold_until=report["nextKnownAllowedAt"])
    if lease is None:
        return None
    envelope = copy.deepcopy(envelope)
    envelope["pilot"] = updated
    scope.require(remote.remote_head(public) == public_base)
    head = commit_pair(repo, private_base, raw, gate_raw, envelope, gate_state)
    return BatchReceipt(repo, head, public, public_base, ticket, lease,
                        archive, archive_date, expected_sha)


def recover(repo, base, *, now):
    """Recover both expired reservations together, without network or replay."""
    repo = Path(repo).resolve()
    envelope, raw = store.load(repo, base)
    state, gate_raw = shared.load(repo, base)
    ticket = envelope["pilot"]["reservation"]
    lease = state["reservation"]
    scope.require(ticket is not None and lease is not None
                  and lease["lane"] == "batch_qualification"
                  and lease["reservedAt"] == ticket["reservedAt"]
                  and now >= ticket["reservedAt"] + max(gate.TTL, pilot.RESERVATION_TTL))
    updated = copy.deepcopy(envelope)
    updated["pilot"] = pilot.abandon(envelope["pilot"], now=now)
    finished = gate.abandon(state, now=now)
    return commit_pair(repo, base, raw, gate_raw, updated, finished)


def worker():
    """Internal subprocess only; no Git credentials or repository writes."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reserved", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--archive-date", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--bulk-input", type=Path)
    parser.add_argument("--bulk-output", type=Path)
    args = parser.parse_args()
    scope.require((args.bulk_input is None) == (args.bulk_output is None))
    from scripts.concerts_cloud_sync import generic_publisher_genre_attested
    scope.require(0 < args.reserved.stat().st_size <= match.MAX_BYTES and not args.result.exists())
    envelope = git_store.decode(args.reserved.read_bytes())
    store.validate(envelope)
    ticket = envelope["pilot"]["reservation"]
    now = int(time.time())
    archive_date = dt.date.fromisoformat(args.archive_date)
    builder = None
    if args.bulk_input is not None:
        scope.require(args.bulk_input.is_file() and not args.bulk_input.is_symlink()
                      and 0 < args.bulk_input.stat().st_size <= match.MAX_BYTES
                      and not args.bulk_output.exists())
        source = git_store.decode(args.bulk_input.read_bytes())
        scope.require(set(source) == {"public","single"})
        builder = bulk.BulkAdmission(source["public"],source["single"],ticket,
                    now=now,genre_attested=generic_publisher_genre_attested)
    updated, report = pilot.execute(envelope["pilot"], ticket, now=now,
                         archive=args.archive, archive_date=archive_date, expected_sha=args.sha,
                         genre_attested=generic_publisher_genre_attested,
                         observe_hold=lambda reason: print('hold_reason='+reason, flush=True),
                         **({"on_qualified":builder.observe} if builder else {}))
    result = store.completed_envelope(envelope, updated, report, ticket, now=now,
                                      archive_date=archive_date, expected_sha=args.sha)
    if builder is not None:
        match.write_atomic(args.bulk_output,git_store.encode(builder.result()))
    match.write_atomic(args.result, git_store.encode(result))


if __name__ == "__main__":
    worker()
