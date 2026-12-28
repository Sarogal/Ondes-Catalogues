"""Protected backfill adapter using the existing name lease and private checkpoint."""
import datetime as dt
import os
from pathlib import Path
import sys
import tempfile

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as git_store
from scripts import musicbrainz_match_storage as match
from scripts import musicbrainz_batch_pilot_storage as store
from scripts import musicbrainz_batch_qualification as batch
from scripts import music_international_admission_client as client
from scripts import music_wikidata_lane_preflight as preflight
from scripts import music_wikidata_remote_lease as remote
from scripts import music_wikidata_bounded_process as bounded
from scripts import music_logo_backfill as backfill


def execute(receipt, public_repo, public_base, *, clock):
    scope.require(receipt._ticket["lane"] == "name_research")
    public, private, base = Path(public_repo).resolve(), receipt._repo, receipt._base
    scope.require(remote.remote_head(public) == public_base)
    admissions = preflight.publisher.load(public, public_base)["admissions"]
    raw = match.committed_bytes(private, base, match.NAME_RESEARCH)
    scope.require(raw is not None)
    memory = git_store.decode(raw)
    envelope, _ = store.load(private, base)
    today = dt.datetime.fromtimestamp(receipt._ticket["reservedAt"], dt.timezone.utc).date()
    logo_ids, origin_ids = backfill.plan(memory, admissions, today=today, batch=envelope)
    selected = sorted(logo_ids + origin_ids)
    scope.require(bool(selected))
    with tempfile.TemporaryDirectory(prefix="music-logos-") as folder:
        root = Path(folder)
        source, target = root/"ids.json", root/"result.json"
        source.write_bytes(git_store.encode(selected))
        argv = [sys.executable, "-m", "scripts.music_wikidata_protected_logo_backfill", str(source), str(target)]
        env = {"PATH": os.defpath, "HOME": folder, "LC_ALL": "C.UTF-8",
               "PYTHONDONTWRITEBYTECODE": "1", "GIT_CONFIG_NOSYSTEM": "1"}
        def operation():
            scope.require(remote.remote_head(public) == public_base)
            with tempfile.TemporaryFile(dir=root) as log:
                bounded.run(argv, cwd=public, output=log, env=env,
                    timeout=bounded.budget("name_research",
                        remaining=receipt._ticket["reservedAt"]+remote.gate.TTL-clock()))
            scope.require(target.is_file() and not target.is_symlink()
                          and 0 < target.stat().st_size <= 4_000_000
                          and remote.remote_head(public) == public_base)
            response = git_store.decode(target.read_bytes())
            scope.require(set(response) == {"entities", "retryAfter"}
                          and type(response["retryAfter"]) is int and response["retryAfter"] >= 0
                          and (response["entities"] is None) == (response["retryAfter"] > 0))
            updated = backfill.apply(memory, admissions, selected, response["entities"], today=today, batch=envelope)
            return (updated, response["entities"] is None), response["retryAfter"]
        def checkpoint(prior, result):
            scope.require(prior == raw and remote.remote_head(public) == public_base)
            return git_store.encode(result[0])
        updated, held = receipt.execute(operation, clock=clock, name_checkpoint=checkpoint)
    rows = updated[backfill.FIELD]["groups"]
    return {"logoBackfillChecked": 0 if held else len(logo_ids),
            "logoBackfillFound": 0 if held else sum(rows[q]["status"] == "found" for q in logo_ids),
            "countryOnlyChecked": 0 if held else len(origin_ids),
            "serviceHeld": held, "eventPublicationAllowed": False}


def collect(ids, *, transport=None):
    scope.require(isinstance(ids, list) and 1 <= len(ids) <= backfill.LIMIT
                  and all(backfill.contract.qid(q) for q in ids) and ids == sorted(set(ids)))
    transport = transport if transport is not None else batch.WikidataBatchClient()
    try:
        return {"entities": transport.fetch_entities(ids), "retryAfter": 0}
    except client.ServiceHeld as exc:
        return {"entities": None, "retryAfter": max(3600, exc.retry_after)}


def main():
    source, target = map(Path, sys.argv[1:])
    scope.require(source.is_file() and source.stat().st_size <= 10000 and not target.exists())
    response = collect(git_store.decode(source.read_bytes()))
    data = git_store.encode(response)
    scope.require(0 < len(data) <= 4_000_000)
    target.write_bytes(data)


if __name__ == "__main__":
    main()
