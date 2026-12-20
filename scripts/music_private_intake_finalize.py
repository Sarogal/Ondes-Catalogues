"""Finalize an authenticated preview without another collection or proof pass.

Correction-only changes retain priority in this natural cycle. A new approved
batch can be recorded only on exact bases and with its exact private receipt.
No rebase or retry of an authenticated approval commit is authorized here.
"""
import argparse
import datetime as dt
import hashlib
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

from automation.concerts import approval_preflight as preflight
from scripts import music_private_intake_context as context
from scripts import music_publisher_registry_git as storage
from scripts.concert_artist_scope_contract import require

ROOT = Path(__file__).resolve().parents[1]
LEDGER = "automation/concerts/approved.json"
REPORT = "automation/concerts/intake/approval-preflight.json"
CORRECTIONS = {"lineupCorrections", "existingVenueGeoCorrections",
               "editorialCorrections", "artistIdentityRetirements"}
MAX_LEDGER = 20_000_000


def read(path, limit=storage.MAX_BYTES):
    require(not path.is_symlink() and path.is_file()
            and 0 < path.stat().st_size <= limit)
    return storage.decode(path.read_bytes())


def digest(data):
    raw = storage.encode(data)
    require(len(raw) <= MAX_LEDGER)
    return hashlib.sha256(raw).hexdigest()


def validate(snapshot, receipt, selected, *, applied, today):
    require(isinstance(receipt, dict) and receipt.get("musicAuthenticated") is True
            and receipt.get("musicSnapshotPublicBase") == snapshot.public_base
            and receipt.get("musicSnapshotPrivateBase") == snapshot.private_base
            and receipt.get("publicationAllowed") is False
            and receipt.get("applied") is applied
            and receipt.get("musicApprovalDigest") == digest(selected))
    previous = snapshot.read_approvals()
    additions = preflight.check_append_only(previous, selected, today)
    require(type(receipt.get("newApprovals")) is int
            and receipt["newApprovals"] == len(additions)
            and receipt.get("publishableEvents") == len(additions)
            and receipt.get("validatedByPublisher") is bool(additions)
            and receipt.get("status") in (("validated", "partially_validated")
                                           if additions else ("no_changes",)))
    return previous, len(additions)


def correction_only(previous, current):
    """Independently preflighted legacy lanes only append correction rows."""
    require(isinstance(current, dict) and set(previous) <= set(current))
    changed = False
    for key in current:
        if key in previous and current[key] == previous[key]:
            continue
        require(key in CORRECTIONS)
        old, new = previous.get(key, []), current[key]
        require(isinstance(old, list) and isinstance(new, list)
                and len(new) > len(old) and new[:len(old)] == old)
        changed = True
    return changed


def finalize(snapshot, *, code, live, selection, today):
    require(not selection.resolve().is_relative_to(live)
            and not selection.resolve().is_relative_to(code))
    context.assert_external_outputs(snapshot, selection, live / LEDGER, live / REPORT)
    receipt, selected = read(live / REPORT), read(selection, MAX_LEDGER)
    previous, count = validate(snapshot, receipt, selected, applied=False, today=today)
    context.check_live_bases(snapshot, code_root=code, live_root=live)
    current = read(live / LEDGER, MAX_LEDGER)
    if current != previous:
        require(correction_only(previous, current))
        receipt["musicDeferredForCorrections"] = True
    elif count:
        # Never destroy a protected correction or history. Apply only the
        # exact independently previewed selection on the unchanged ledger.
        context.check_live_bases(snapshot, code_root=code, live_root=live)
        require(read(live / LEDGER, MAX_LEDGER) == previous)
        preflight.atomic_store(live / LEDGER, selected)
        receipt["applied"] = True
    preflight.atomic_store(live / REPORT, receipt)
    return receipt["applied"]


def committed_file(repo, head, path):
    raw = storage.git(repo, "ls-tree", "-z", head, "--", path)
    require(raw.endswith(b"\x00") and raw.count(b"\x00") == 1)
    meta, name = raw[:-1].split(b"\t", 1)
    mode, kind, oid = meta.decode("ascii").split()
    require(mode == "100644" and kind == "blob" and name.decode() == path
            and storage.SHA.fullmatch(oid))
    return storage.read_blob(repo, oid)


def before_push(snapshot, *, code, live, today, deferred_selection=None):
    head = context.check_live_commit(snapshot, code_root=code, live_root=live)
    receipt = committed_file(live, head, REPORT)
    ledger = committed_file(live, head, LEDGER)
    if deferred_selection is None:
        _, count = validate(snapshot, receipt, ledger, applied=True, today=today)
        require(count > 0 and not receipt.get("musicDeferredForCorrections", False))
    else:
        # Even the correction-only route may not silently append a new
        # event approval after finalization. Compare the actual Git blob.
        context.assert_external_outputs(snapshot, deferred_selection)
        require(not deferred_selection.resolve().is_relative_to(live)
                and not deferred_selection.resolve().is_relative_to(code))
        previous, _ = validate(snapshot, receipt, read(deferred_selection, MAX_LEDGER),
                               applied=False, today=today)
        require(receipt.get("musicDeferredForCorrections") is True
                and correction_only(previous, ledger))
    require(context.check_live_commit(snapshot, code_root=code, live_root=live) == head)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("finalize", "before-push"))
    parser.add_argument("--live", required=True, type=Path)
    parser.add_argument("--music-public-checkout", required=True, type=Path)
    parser.add_argument("--music-private-checkout", required=True, type=Path)
    parser.add_argument("--selected", type=Path)
    args = parser.parse_args()
    try:
        live = args.live.resolve()
        snapshot = context.load(args, code_root=ROOT, live_root=live,
                                committed=args.phase == "before-push")
        today = dt.datetime.now(ZoneInfo("Europe/Paris")).date()
        if args.phase == "finalize":
            require(args.selected is not None)
            applied = finalize(snapshot, code=ROOT, live=live,
                               selection=args.selected, today=today)
            print("true" if applied else "false")
        else:
            before_push(snapshot, code=ROOT, live=live, today=today,
                        deferred_selection=args.selected)
    except Exception:
        print("Authenticated private intake refused; no push authorized.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
