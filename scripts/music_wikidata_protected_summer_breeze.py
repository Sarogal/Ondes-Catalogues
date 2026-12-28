"""Protected static Summer Breeze 2027 announcement collection in an existing weekly slot.

The bounded child receives only a UTC date and output path; no private data
or Git credentials. The parent reparses exact bytes before the fixed private
checkpoint. A missing HTML layout is held, never treated as an empty roster.
"""
import base64
import binascii
from datetime import date, datetime, timezone
import os
from pathlib import Path
import sys
import tempfile

from scripts import concert_artist_scope_contract as scope
from scripts import music_summer_breeze_client as client
from scripts import music_summer_breeze_preview as reader
from scripts import music_summer_breeze_schedule as schedule
from scripts import music_summer_breeze_research_storage as storage
from scripts import music_publisher_registry_git as git_store
from scripts import music_wikidata_bounded_process as bounded
from scripts import music_wikidata_lane_preflight as preflight
from scripts import music_wikidata_remote_lease as remote
from scripts.music_international_admission_client import ServiceHeld

MAX_RESULT = 1_000_000


def collect(today, *, transport=None):
    scope.require(type(today) is date)
    transport = client.Client() if transport is None else transport
    try:
        document = transport.collect(today=today)
        reader.preview(reader.SOURCE, reader.EDITION, today, today, document)
        return {"document": base64.b64encode(document).decode("ascii"), "retryAfter": 0}
    except ServiceHeld as exc:
        scope.require(type(exc.retry_after) is int and exc.retry_after > 0)
        return {"document": None, "retryAfter": max(3600, exc.retry_after)}


def read_response(response, *, today):
    scope.require(isinstance(response, dict) and set(response) == {"document", "retryAfter"}
                  and type(response["retryAfter"]) is int and response["retryAfter"] >= 0
                  and (response["document"] is None) == (response["retryAfter"] > 0))
    if response["document"] is None:
        scope.require(response["retryAfter"] >= 3600)
        return None, response["retryAfter"]
    encoded = response["document"]
    scope.require(isinstance(encoded, str) and 0 < len(encoded) <= MAX_RESULT)
    try:
        document = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("Invalid Summer Breeze transport response") from None
    scope.require(0 < len(document) <= client.MAX_HTML)
    reader.preview(reader.SOURCE, reader.EDITION, today, today, document)
    return {"edition": reader.EDITION, "document": document, "source": reader.SOURCE}, 0


def execute(receipt, public_repo, public_base, *, clock):
    scope.require(receipt._ticket["lane"] == "name_research")
    public, private, base = Path(public_repo).resolve(), receipt._repo, receipt._base
    reserved = receipt._ticket["reservedAt"]
    today = datetime.fromtimestamp(reserved, timezone.utc).date()
    scope.require(public != private and remote.remote_head(public) == public_base
                  and schedule.due(private, base, now=reserved))
    preflight.publisher.load(public, public_base)
    _, prior = storage.prior(private, base, today=today)
    with tempfile.TemporaryDirectory(prefix="music-summer-breeze-") as folder:
        root = Path(folder)
        target = root / "result.json"
        argv = [sys.executable, "-m", "scripts.music_wikidata_protected_summer_breeze",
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
        result = receipt.execute(operation, clock=clock, summer_breeze_capture=True)

    head = remote.remote_head(private)
    _, after = storage.prior(private, head, today=today)
    expected = prior if result is None else storage.memory.observe(prior,
        source=reader.SOURCE, edition=reader.EDITION, observed_on=today, today=today,
        document=result["document"])
    scope.require(after == expected and remote.remote_head(public) == public_base)
    count = len(after["snapshots"]) - len(prior["snapshots"])
    rows = 0 if result is None else len(reader.preview(reader.SOURCE, reader.EDITION,
                                                        today, today, result["document"])["rows"])
    return {"summerBreezeCardsObserved": rows, "summerBreezeSnapshotsAdded": count,
            "serviceHeld": result is None, "sourceAuthenticated": False,
            "admissionsAdded": 0, "eventPublicationAllowed": False}


def validate_metrics(report):
    count, added, held = (report.get(k) for k in (
        "summerBreezeCardsObserved", "summerBreezeSnapshotsAdded", "serviceHeld"))
    scope.require(type(count) is int and type(added) is int and type(held) is bool
                  and 0 <= count <= reader.MAX_ROWS and 0 <= added <= 1
                  and held == (count == 0) and (count > 0 or added == 0)
                  and (count == 0 or count >= len(reader.DAYS)))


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
