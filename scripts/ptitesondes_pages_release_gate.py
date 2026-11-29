"""Fail-closed Pages reconciliation of approved historical corrections.

This does NOT authorize general history edits or publication. It checks that
the live GitHub Pages pair differs from committed public JSON *solely* in
the school-only time field already verified by merge_policy, or a GPS-only
transition already recorded in the trusted Git ledger.
The existing public Pages deployment workflow remains the sole publisher.
"""
import json
import hashlib
import subprocess
from datetime import datetime
import os
from pathlib import Path
from time import sleep
from urllib.error import HTTPError, URLError

from merge_policy import MOMO_HISTORY_ID, historical_event_unchanged, byid
from ptitesondes_pages_verify import ROOT, ORIGIN, LIMITS, get_json
from ptitesondes_places import validate as validate_places, assert_append_only
from ptitesondes_historical_gps_ledger import reconcile, SCHEMA

LEDGER_PATH = Path("reviews/ptitesondes-historical-gps-ledger.json")
RECEIPT_PATH = Path("reviews/ptitesondes-pages-publisher-receipt.json")
RECEIPT_SCHEMA = "ptitesondes.publisher_pages_receipt.v1"


def pages_pending_momo_only(committed, served):
    """True only when precisely the approved historic Momo edit is missing."""
    if not isinstance(committed, dict) or not isinstance(served, dict):
        return False
    names = {"sorties.json", "lieux.json"}
    if set(committed) != names or set(served) != names:
        return False
    if committed["lieux.json"] != served["lieux.json"]:
        return False
    current = committed["sorties.json"]
    previous = served["sorties.json"]
    if not isinstance(current, dict) or not isinstance(previous, dict):
        return False
    if set(current) != set(previous) or current.get("version") != 3:
        return False
    if any(current[k] != previous[k] for k in current if k != "events"):
        return False
    newer, older = current.get("events"), previous.get("events")
    if not isinstance(newer, list) or not isinstance(older, list):
        return False
    if len(newer) != len(older) or len(newer) < 100:
        return False
    found, ids = 0, set()
    for existing, published in zip(newer, older):
        if not isinstance(existing, dict) or not isinstance(published, dict):
            return False
        uid = existing.get("id")
        if not isinstance(uid, str) or not uid or uid in ids:
            return False
        ids.add(uid)
        if existing == published:
            continue
        if uid != MOMO_HISTORY_ID or not historical_event_unchanged(
                published, existing):
            return False
        found += 1
    return found == 1


def pages_pending_gps_only(committed, served, ledger):
    """Only retry a committed, ledger-bound GPS repair, not arbitrary drift."""
    try:
        if (set(committed) != {"sorties.json", "lieux.json"}
                or set(served) != set(committed)
                or committed["lieux.json"] != served["lieux.json"]):
            return False
        new, old = committed["sorties.json"], served["sorties.json"]
        if (set(new) != set(old) or new.get("version") != 3
                or any(new[k] != old[k] for k in new if k not in ("events", "updated_at"))):
            return False
        a, b = datetime.fromisoformat(new["updated_at"]), datetime.fromisoformat(old["updated_at"])
        if a.tzinfo is None or b.tzinfo is None or a < b:
            return False
        newer, older = new["events"], old["events"]
        if (not isinstance(newer, list) or not isinstance(older, list)
                or len(newer) != len(older) or len(newer) < 100
                or [e["id"] for e in newer] != [e["id"] for e in older]):
            return False
        if ledger.get("schema") != SCHEMA or set(ledger) != {"schema", "repairs"}:
            return False
        changed = {n["id"] for n, o in zip(newer, older) if n != o}
        if not changed or not changed <= ledger["repairs"].keys():
            return False
        subset = {"schema": SCHEMA, "repairs": {uid: ledger["repairs"][uid] for uid in changed}}
        effective = reconcile(old, new, subset)
        return effective["events"] == newer
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return False


def catalogue_digest(pair):
    """Canonical digest of the two public JSON documents, not private input."""
    return hashlib.sha256(json.dumps(pair, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def append_transition(before, after):
    """Only an exact monotonic append; no new exception to historical guards."""
    try:
        if set(before) != set(after) or set(after) != set(LIMITS):
            return False
        old, new = before["sorties.json"], after["sorties.json"]
        if (set(old) != set(new) or any(old[k] != new[k] for k in old
                                        if k not in ("updated_at", "events"))):
            return False
        a, b = byid(old), byid(new)
        if not all(b.get(uid) == row for uid, row in a.items()):
            return False
        x, y = datetime.fromisoformat(old["updated_at"]), datetime.fromisoformat(new["updated_at"])
        if x.tzinfo is None or y.tzinfo is None or y < x:
            return False
        assert_append_only(before["lieux.json"], after["lieux.json"])
        return len(b) > len(a) or len(after["lieux.json"]["places"]) > len(before["lieux.json"]["places"])
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return False


def make_receipt(before, after):
    if not append_transition(before, after):
        return None
    return {"schema": RECEIPT_SCHEMA, "before_sha256": catalogue_digest(before),
            "after_sha256": catalogue_digest(after)}


def pages_pending_publisher_append(committed, served, receipt):
    """A replay is allowed only for the exact previous and next approved pair."""
    try:
        expected = make_receipt(served, committed)
        return expected is not None and type(receipt) is dict and receipt == expected
    except (ValueError, TypeError, OverflowError):
        return False


MIXED_RECEIPT_SCHEMA = "ptitesondes.publisher_pages_mixed_receipt.v1"


def make_mixed_receipt(before, after, ledger):
    """Authorize only appends combined with already approved historical repairs.

    Each mutated old row must be exactly reconstructed by the trusted ledger
    (or the existing narrowly approved Momo time correction). The ordinary
    strict append guard then applies to that reconstructed baseline.
    """
    try:
        if set(before) != set(LIMITS) or set(after) != set(LIMITS):
            return None
        old, new = before["sorties.json"], after["sorties.json"]
        a, b = byid(old), byid(new)
        if not a.keys() <= b.keys():
            return None
        changed = {uid for uid, row in a.items() if b[uid] != row}
        if not changed:
            return None
        gps_ids = {uid for uid in changed
                   if not historical_event_unchanged(a[uid], b[uid])}
        effective = old
        if gps_ids:
            if (not isinstance(ledger, dict) or set(ledger) != {"schema", "repairs"}
                    or ledger["schema"] != SCHEMA or not isinstance(ledger["repairs"], dict)
                    or not gps_ids <= ledger["repairs"].keys()):
                return None
            subset = {"schema": SCHEMA, "repairs": {
                uid: ledger["repairs"][uid] for uid in gps_ids}}
            effective = reconcile(old, new, subset)
        effective = dict(effective, events=[
            b[row["id"]] if row["id"] in changed - gps_ids else row
            for row in effective["events"]])
        baseline = dict(before, **{"sorties.json": effective})
        if not append_transition(baseline, after):
            return None
        # Bind the exact catalogue pair and the proof used for historical GPS
        # rows. Unrelated later repairs cannot impersonate this archived proof.
        return {"schema": MIXED_RECEIPT_SCHEMA, "before_sha256": catalogue_digest(before),
                "after_sha256": catalogue_digest(after),
                "ledger_sha256": catalogue_digest(ledger)}
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None


def pages_pending_publisher_mixed(committed, served, receipt, ledger):
    try:
        expected = make_mixed_receipt(served, committed, ledger)
        return expected is not None and type(receipt) is dict and receipt == expected
    except (ValueError, TypeError, OverflowError):
        return False


HISTORY_LIMIT = 12
HISTORY_DEPTH = 100


def git_transitions():
    """Read bounded first-parent catalogue transitions from the trusted checkout.

    Each step carries the proof present at that exact commit, not an arbitrary
    receipt from the latest tree. Missing/shallow history cannot authorize replay.
    """
    revisions = subprocess.check_output(
        ["git", "log", "--first-parent", "--full-history", "--format=%H",
         "-n", str(HISTORY_LIMIT), "HEAD", "--",
         "docs/ptitesondes/sorties.json", "docs/ptitesondes/lieux.json"],
        timeout=15, text=True).splitlines()

    def read(ref, path, limit, optional=False):
        try:
            raw = subprocess.check_output(
                ["git", "show", ref + ":" + str(path)],
                stderr=subprocess.DEVNULL, timeout=15)
        except subprocess.CalledProcessError:
            if optional:
                return None
            raise
        if len(raw) > limit:
            raise ValueError("Historical proof oversized")
        return json.loads(raw)

    def pair(ref):
        return {name: read(ref, "docs/ptitesondes/" + name, size)
                for name, size in LIMITS.items()}

    for ref in revisions:
        if len(ref) != 40 or any(c not in "0123456789abcdef" for c in ref):
            raise ValueError("Invalid historical revision")
        before, after = pair(ref + "^1"), pair(ref)
        if before == after:
            continue
        yield (before, after, read(ref, RECEIPT_PATH, 1024, optional=True),
               read(ref, LEDGER_PATH, 1000000, optional=True))


def pages_pending_verified_history(committed, served, transitions):
    """Require an unbroken backwards path of individually authorized changes.

    A historical append needs its exact receipt; GPS and Momo retain their
    existing narrow validators. No arbitrary Git commit authorizes publication.
    """
    try:
        if committed == served:
            return False
        current = committed
        for index, (before, after, receipt, ledger) in enumerate(transitions):
            if index >= HISTORY_LIMIT or after != current or before == after:
                return False
            validate_places(before["lieux.json"])
            validate_places(after["lieux.json"])
            if not (pages_pending_publisher_append(after, before, receipt)
                    or pages_pending_publisher_mixed(after, before, receipt, ledger)
                    or pages_pending_momo_only(after, before)
                    or pages_pending_gps_only(after, before, ledger)):
                return False
            if before == served:
                return True
            current = before
        return False
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError,
            OSError, subprocess.SubprocessError):
        return False


def record_publisher_append():
    """Called only inside the guarded archive step after independent checks."""
    before = {name: json.loads(subprocess.check_output(
        ["git", "show", "HEAD:docs/ptitesondes/" + name], timeout=15))
        for name in LIMITS}
    after = {name: json.loads((ROOT / name).read_text(encoding="utf-8")) for name in LIMITS}
    receipt = make_receipt(before, after)
    if receipt is None and LEDGER_PATH.is_file() and not LEDGER_PATH.is_symlink():
        ledger = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
        receipt = make_mixed_receipt(before, after, ledger)
    if receipt is None:
        print("Transition hors ajout strict : aucun nouveau reçu de rattrapage.")
        return
    if RECEIPT_PATH.is_symlink():
        raise ValueError("Unsafe publisher receipt path")
    RECEIPT_PATH.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print("Reçu de publication : paire précédente et paire validée liées.")


TRANSIENT_PAGES_HTTP = frozenset({408, 429, 500, 502, 503, 504})
PAGES_RETRY_DELAYS = (5, 15, 30)


def read_pages_pair(read, pause=None):
    """Retry only transient transport failures, never an unverified snapshot.

    Each attempt reads the entire pair anew from the existing fixed Pages
    origin. A persistent failure is propagated: no cache, Git substitution
    or permission to publish.
    """
    pause = pause or sleep
    for attempt in range(len(PAGES_RETRY_DELAYS) + 1):
        try:
            return {name: read(ORIGIN + name, size) for name, size in LIMITS.items()}
        except HTTPError as exc:
            if exc.code not in TRANSIENT_PAGES_HTTP or attempt == len(PAGES_RETRY_DELAYS):
                raise
            reason = "HTTP " + str(exc.code)
        except (URLError, TimeoutError, ConnectionError) as exc:
            if attempt == len(PAGES_RETRY_DELAYS):
                raise
            reason = type(exc).__name__
        delay = PAGES_RETRY_DELAYS[attempt]
        print(f"::warning::Pages temporairement indisponible ({reason}); "
              f"nouvelle lecture complète dans {delay} s.")
        pause(delay)


def status(read=get_json, root=ROOT, ledger_path=LEDGER_PATH, receipt_path=RECEIPT_PATH,
           history=None, pause=None):
    committed = {
        name: json.loads((Path(root) / name).read_text(encoding="utf-8"))
        for name in LIMITS
    }
    validate_places(committed["lieux.json"])
    served = read_pages_pair(read, pause)
    validate_places(served["lieux.json"])
    if committed == served:
        return "identical"
    receipt = None
    receipt_file = Path(receipt_path)
    if receipt_file.is_file() and not receipt_file.is_symlink():
        try:
            if receipt_file.stat().st_size > 1024:
                raise ValueError("Oversized receipt")
            receipt = json.loads(receipt_file.read_text(encoding="utf-8"))
            if pages_pending_publisher_append(committed, served, receipt):
                return "approved_publisher_append"
        except (ValueError, OSError, UnicodeError):
            print("::warning::Reçu de publication non exploitable.")
    if pages_pending_momo_only(committed, served):
        return "approved_momo_only"
    ledger_file = Path(ledger_path)
    if ledger_file.is_file() and not ledger_file.is_symlink():
        ledger = json.loads(ledger_file.read_text(encoding="utf-8"))
        if pages_pending_publisher_mixed(committed, served, receipt, ledger):
            return "approved_publisher_append"
        if pages_pending_gps_only(committed, served, ledger):
            return "approved_gps_only"
    if history is not None and pages_pending_verified_history(committed, served, history()):
        return "approved_publisher_history"
    return "unexpected_difference"


def main():
    # An unreachable Pages endpoint must stop this special release (fail closed).
    state = status(history=git_transitions)
    pending = state in ("approved_momo_only", "approved_gps_only", "approved_publisher_append",
                        "approved_publisher_history")
    if state == "identical":
        print("Pages identique à Git : aucun rattrapage nécessaire.")
    elif state == "approved_publisher_append":
        print("Ajout Publisher déjà validé dans Git, absent de Pages : rejeu exact autorisé.")
    elif state == "approved_publisher_history":
        print("Historique Git continu et vérifié : rejeu exact des versions archivées autorisé.")
    elif state == "approved_momo_only":
        print("Correction scolaire Momo approuvée dans Git, absente des Pages : déploiement autorisé.")
    elif state == "approved_gps_only":
        print("Corrections GPS inscrites au registre Git, absentes des Pages : rattrapage autorisé.")
    else:
        print("::warning::Écart Pages/Git hors corrections historiques approuvées : aucune dérogation de déploiement.")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write("changed=" + str(pending).lower() + "\n")
            handle.write("replay=" + str(state in ("approved_publisher_append", "approved_publisher_history")).lower() + "\n")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--record-publisher-append", action="store_true")
    if parser.parse_args().record_publisher_append:
        record_publisher_append()
    else:
        main()
