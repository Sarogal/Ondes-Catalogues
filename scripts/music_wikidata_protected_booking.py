"""One isolated NecroFury roster collection under the existing name lease.

The child sees only the UTC observation day, never private artist identities,
credentials or Git state. It returns unqualified hints. The trusted parent
validates and persists the append-only report with the shared lease release.
"""
from datetime import date, datetime, timezone
import os
from pathlib import Path
import sys
import tempfile

from scripts import concert_artist_scope_contract as scope
from scripts import music_booking_roster_client as client
from scripts import music_booking_roster_discovery as discovery
from scripts import music_booking_roster_memory as memory
from scripts import music_booking_roster_schedule as schedule
from scripts import music_publisher_registry_git as git_store
from scripts import music_wikidata_bounded_process as bounded
from scripts import music_wikidata_lane_preflight as preflight
from scripts import music_wikidata_remote_lease as remote
from scripts.music_international_admission_client import ServiceHeld

MAX_RESULT = 2_000_000


class UnqualifiedIndex:
    def lookup(self, name):
        return {"status": "unknown", "identityKey": None,
                "requiresIndependentEventIdentity": True, "eventPublicationAllowed": False}


def collect(today, *, transport=None):
    scope.require(type(today) is date)
    transport = client.Client() if transport is None else transport
    try:
        report = transport.collect(today=today, name_index=UnqualifiedIndex())
        memory.observation(report, today=today)
        return {"report": report, "retryAfter": 0}
    except ServiceHeld as exc:
        return {"report": None, "retryAfter": max(3600, exc.retry_after)}


def read_response(response, *, today):
    scope.require(isinstance(response, dict) and set(response) == {"report", "retryAfter"}
                  and type(response["retryAfter"]) is int and response["retryAfter"] >= 0
                  and (response["report"] is None) == (response["retryAfter"] > 0))
    report = response["report"]
    if report is not None:
        _, snapshot = memory.observation(report, today=today)
        scope.require(snapshot["observedOn"] == today.isoformat())
    return report, response["retryAfter"]


def execute(receipt, public_repo, public_base, *, clock):
    scope.require(receipt._ticket["lane"] == "name_research")
    public, private, base = Path(public_repo).resolve(), receipt._repo, receipt._base
    reserved = receipt._ticket["reservedAt"]
    today = datetime.fromtimestamp(reserved, timezone.utc).date()
    scope.require(remote.remote_head(public) == public_base
                  and schedule.due(private, base, now=reserved))
    preflight.publisher.load(public, public_base)
    _, prior = remote.booking_prior(private, base, today=today)
    with tempfile.TemporaryDirectory(prefix="music-booking-") as folder:
        root = Path(folder)
        target = root / "result.json"
        argv = [sys.executable, "-m", "scripts.music_wikidata_protected_booking",
                today.isoformat(), str(target)]
        env = {"PATH": os.defpath, "HOME": folder, "LC_ALL": "C.UTF-8",
               "PYTHONDONTWRITEBYTECODE": "1", "GIT_CONFIG_NOSYSTEM": "1"}

        def operation():
            scope.require(remote.remote_head(public) == public_base)
            with tempfile.TemporaryFile(dir=root) as log:
                bounded.run(argv, cwd=public, output=log, env=env,
                            timeout=bounded.budget("name_research",
                                remaining=reserved+remote.gate.TTL-clock()))
            scope.require(target.is_file() and not target.is_symlink()
                          and 0 < target.stat().st_size <= MAX_RESULT
                          and remote.remote_head(public) == public_base)
            return read_response(git_store.decode(target.read_bytes()), today=today)
        report = receipt.execute(operation, clock=clock, booking_report=True)
    head = remote.remote_head(private)
    _, after = remote.booking_prior(private, head, today=today)
    expected = memory.observe(prior, report, today=today) if report is not None else prior
    scope.require(after == expected and remote.remote_head(public) == public_base)
    count = len(after["snapshots"]) - len(prior["snapshots"])
    return {"bookingProfilesObserved": 0 if report is None else len(report["profileHints"]),
            "bookingSnapshotsAdded": count, "serviceHeld": report is None,
            "eventPublicationAllowed": False}


def validate_metrics(report):
    count, added = report.get("bookingProfilesObserved"), report.get("bookingSnapshotsAdded")
    held = report.get("serviceHeld")
    scope.require(type(count) is int and type(added) is int and type(held) is bool
                  and 0 <= count <= discovery.MAX_ROWS and 0 <= added <= 1
                  and held == (count == 0) and (count > 0 or added == 0))


def main():
    scope.require(len(sys.argv) == 3)
    today = date.fromisoformat(sys.argv[1])
    target = Path(sys.argv[2])
    scope.require(not target.exists() and not target.is_symlink())
    response = collect(today)
    read_response(response, today=today)
    payload = git_store.encode(response)
    scope.require(0 < len(payload) <= MAX_RESULT)
    target.write_bytes(payload)


if __name__ == "__main__":
    main()
