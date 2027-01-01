"""Private offline history of actual official-root revisits (no source rewards)."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from automation.common import adaptive_source_shadow as shadow
from source_transport_observation import validate_cost, totals

SCHEMA = "grossesondes.festival.adaptive-official-watch.v1"
FILE = "adaptive-official-watch.json"
METHOD = "official_root_urllib"
SIGNALS = ("date", "lineup", "price", "eventStatus", "place", "futureEdition",
           "ticketStatus", "ticketLinks", "linkedEdition")
FINGERPRINTS = {"baseline", "changed", "unchanged", None}
REVIEW_FIELDS = {"source", "when", "fingerprint", "analysisComplete", "signals"}
SOURCE = re.compile(r"festival-official:[a-f0-9]{64}")


def safe_path(root, filename):
    root = Path(root).resolve(strict=True)
    target = root / filename
    shadow.require(root.is_dir() and not target.is_symlink() and target.resolve().parent == root,
                   "Invalid private checkpoint path")
    return target


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def identity(url):
    return "festival-official:" + hashlib.sha256(url.encode("utf-8")).hexdigest()


def signal_counts(report, starts, url, slugs, today):
    """Count only root observations emitted during this source's completed pass."""
    counts = dict.fromkeys(SIGNALS, 0)
    for row in report["structured_candidates"][starts["structured_candidates"]:]:
        shadow.require(row["source_url"] == url and row["slug"] in slugs
                       and row["observed_at"] == today
                       and row["publication_authorized"] is False, "Unbound structured hint")
        hints = row["hints"]
        for label, keys in {"date": ("startDate", "endDate"), "lineup": ("new_performers",),
                            "price": ("offer_prices_eur",), "eventStatus": ("sensitive_event_status",),
                            "place": ("place_name_unverified",), "futureEdition": ("new_edition_year",)}.items():
            counts[label] += int(any(k in hints for k in keys))
    for row in report["ticket_status_observed"][starts["ticket_status_observed"]:]:
        shadow.require(row["source"] == url and row["slug"] in slugs
                       and row["observed_at"] == today
                       and row["publication_authorized"] is False, "Unbound ticket observation")
        counts["ticketStatus"] += 1
    # Link leads were produced by this exact root in this loop, but still are
    # not verified destinations, date evidence or independently proven offers.
    for field, key in (("ticket_link_leads_review_only", "ticketLinks"),
                       ("linked_edition_leads_review_only", "linkedEdition")):
        for row in report[field][starts[field]:]:
            shadow.require(row["slug"] in slugs, "Unbound link lead")
            counts[key] += 1
    return counts


def begin(report):
    return {k: len(report[k]) for k in ("structured_candidates", "ticket_status_observed",
                                       "ticket_link_leads_review_only", "linked_edition_leads_review_only")}


def sample(url, captured, today, cost, html_received, fingerprint, completed, signals):
    clean = validate_cost(cost)
    if clean is None:
        return None
    if (captured.tzinfo is None or captured.astimezone(ZoneInfo("Europe/Paris")).date().isoformat() != today
            or clean["kinds"]["root"]["logicalCalls"] != 1
            or any(any(v.values()) for k,v in clean["kinds"].items() if k != "root")):
        return None
    measured = totals(clean)
    if html_received and (not measured["dispatches"] or measured["failedCalls"]):
        return None
    if not html_received and not measured["failedCalls"]:
        return None
    status = ("read" if completed else "error" if measured["dispatches"] else "held")
    row = shadow.observation(identity(url), METHOD, captured.isoformat(), status,
                             pages_read=1 if html_received else None,
                             requests=measured["dispatches"], elapsed_ms=measured["elapsedMs"])
    details = {"source":row["source"], "when":row["when"], "fingerprint":fingerprint,
               "analysisComplete":completed, "signals":signals if completed else None}
    validate_pair(row,details)
    return row,details


def validate_pair(row, details):
    shadow.require(set(details) == REVIEW_FIELDS and SOURCE.fullmatch(row["source"])
                   and row["method"] == METHOD
                   and details["source"] == row["source"] and details["when"] == row["when"]
                   and details["fingerprint"] in FINGERPRINTS
                   and type(details["analysisComplete"]) is bool
                   and details["analysisComplete"] == (row["status"] == "read")
                   and row["pages_read"] in (None,1)
                   and row["requests"] is not None and row["elapsed_ms"] is not None
                   and all(row[k] is None for k in ("raw_leads","verified_new","verified_corrections",
                                                    "duplicates","rejections","stale","confirmed_publications")),
                   "Invalid official-root observation")
    if details["fingerprint"] is not None:
        shadow.require(row["pages_read"] == 1, "Fingerprint without page")
    if details["analysisComplete"]:
        signals=details["signals"]
        shadow.require(details["fingerprint"] is not None and row["pages_read"] == 1
                       and row["requests"] > 0 and isinstance(signals,dict)
                       and set(signals) == set(SIGNALS)
                       and all(type(v) is int and 0 <= v <= 100000 for v in signals.values()),
                       "Incomplete official-root diagnostics")
    else:
        shadow.require(details["signals"] is None, "Partial extraction is not a result")


def build(previous, samples, inventory, now):
    if not samples:
        return None
    pool={identity(url):{"method":METHOD,"group":"urgent" if item["urgent"] else "routine",
                         "mandatory":False} for url,item in inventory.items()}
    shadow.require(len(pool)==len(inventory) and all(r[0]["source"] in pool for r in samples),
                   "Unregistered official-root sample")
    shadow.require(len(samples)<=48 and len({r[0]["source"] for r in samples})==len(samples),
                   "Invalid source-pass budget")
    old_rows=[]; old_details=[]
    if previous is not None:
        shadow.require(previous.get("schema")==SCHEMA and isinstance(previous.get("details"),list),
                       "Invalid official-root checkpoint")
        old_rows=previous["ledger"]["rows"]
        old_details=previous["details"]
        shadow.require(len(old_rows)==len(old_details), "Missing official-root diagnostics")
        for r,d in zip(old_rows,old_details):
            validate_pair(r,d)
    review={}
    for r,d in list(zip(old_rows,old_details))+list(samples):
        validate_pair(r,d)
        shadow.require(datetime.fromisoformat(r["when"]) <= now, "Future official-root observation")
        key=shadow.key(r)
        shadow.require(key not in review or review[key]==d, "Conflicting official-root diagnostics")
        review[key]=d
    ledger=shadow.merge(previous["ledger"] if previous else None,[r for r,_ in samples],now.date())
    details=[review[shadow.key(r)] for r in ledger["rows"]]
    ranking=shadow.ranking(ledger,pool,0,now.date())
    by_source=defaultdict(Counter)
    cutoff=now.date()-timedelta(days=29)
    for r,d in zip(ledger["rows"],details):
        if r["source"] not in pool or datetime.fromisoformat(r["when"]).date()<cutoff:
            continue
        c=by_source[r["source"]]
        c["attempts"]+=1
        c["htmlRead"]+=int(r["pages_read"]==1)
        c["completed"]+=int(d["analysisComplete"])
        c["errors"]+=int(r["status"]=="error")
        c["held"]+=int(r["status"]=="held")
        if d["fingerprint"] is not None:
            c[d["fingerprint"]]+=1
        if d["analysisComplete"]:
            for name,count in d["signals"].items():
                c[name+"ReviewOnly"]+=count
    return {"schema":SCHEMA,"ledger":ledger,"details":details,
            "latest":{**ranking,"selectionApplied":False,"sourceRewards":None,
                      "currentMeasuredRoots":len(samples),
                      "configuredOfficialRoots":len(pool),
                      "recentDiagnostics":{k:dict(v) for k,v in sorted(by_source.items())},
                      "comparison":"Root transport and raw review observations only; no verified editorial yield."}}


def save(folder,samples,inventory,now):
    if not samples:
        return False
    target=safe_path(folder,FILE)
    lock=safe_path(folder,FILE+".lock")
    fd=os.open(lock,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"w") as stream:
        fcntl.flock(stream,fcntl.LOCK_EX)
        result=build(read(target) if target.exists() else None,samples,inventory,now)
        shadow.atomic_json(target,result)
    return True


def capture(samples, report, starts, url, slugs, today, cost, captured,
            html_received, fingerprint, completed):
    """Optional observer failures must not change the watcher or its findings."""
    if cost is None:
        return
    try:
        signals=signal_counts(report,starts,url,slugs,today) if completed else None
        row=sample(url,captured,today,cost,html_received,fingerprint,completed,signals)
        if row is not None:
            samples.append(row)
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
        return
