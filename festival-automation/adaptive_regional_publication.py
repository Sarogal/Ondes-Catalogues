"""Private observation of institution receipts on the actually deployed catalogue.

The official watcher already reads Git main and Pages, and rejects divergence.
Additionally bind those parsed documents to the exact trusted checkout blob and
its existing published-head register. Never fetch, publish, schedule, or score.
"""
from collections import Counter, defaultdict
from datetime import timedelta
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import grossesondes_institutional_receipts as receipts
import adaptive_regional_lineage as lineage
from adaptive_regional_checkpoint import pool_for, safe_path, read, require, shadow, FILE as TRANSPORT_FILE
import adaptive_regional_publication_attempts as publication_attempts
from regional_festival_discovery import load_indexes

SCHEMA="grossesondes.festival.adaptive-regional-publication.v1"
FILE="adaptive-regional-publication.json"
GENESIS_BLOB_SHA="7fca36caba870d327ec5aadb504c46c251956c6d"
FIELDS={"receiptId","source","slug","editionDigest","publishedAt",
        "firstConfirmedDay","confirmedHeadBlobSha"}
MAX_ROWS=10000


def git_blob(data):
    return hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()


def verified_snapshot(pages, git, data, head, today):
    """The checkout and both independently fetched public documents must agree."""
    local=json.loads(data.decode("utf-8-sig"))
    require(pages==git==local and local.get("schema")==1
            and isinstance(head,dict) and head.get("schema")=="grossesondes.published-head.v1"
            and head.get("genesisBlobSha")==GENESIS_BLOB_SHA
            and head.get("currentBlobSha")==git_blob(data)
            and head.get("generatedAt")==local.get("generatedAt")
            and head.get("calendarCount")==len(local["festivals"]),
            "Public snapshots or pinned head disagree")
    as_of=lineage.day(head["generatedAt"])
    require(as_of<=lineage.day(today),"Future public snapshot")
    public_rows=receipts.rows(local)
    journal=head.get(receipts.KEY)
    if journal is None:
        return None
    require(isinstance(journal,dict) and set(journal)=={"schema","headBlobSha","asOf","receipts"}
            and journal["schema"]==receipts.SCHEMA
            and journal["headBlobSha"]==head["currentBlobSha"]
            and lineage.day(journal["asOf"])==as_of
            and isinstance(journal["receipts"],list) and len(journal["receipts"])<=receipts.MAX_RECEIPTS,
            "Receipt journal is not bound to current public head")
    seen=set()
    for receipt in journal["receipts"]:
        receipts.validate_receipt(receipt,as_of)
        require(receipt["receiptId"] not in seen and as_of-lineage.day(receipt["publishedAt"])<timedelta(days=90),
                "Duplicate or expired publisher receipt")
        seen.add(receipt["receiptId"])
    return as_of,head["currentBlobSha"],public_rows,journal["receipts"]


def validate_history(row,today):
    require(isinstance(row,dict) and set(row)==FIELDS
            and isinstance(row["receiptId"],str) and receipts.HEX.fullmatch(row["receiptId"])
            and isinstance(row["editionDigest"],str) and receipts.HEX.fullmatch(row["editionDigest"])
            and isinstance(row["confirmedHeadBlobSha"],str) and receipts.BLOB.fullmatch(row["confirmedHeadBlobSha"])
            and isinstance(row["source"],str) and re.fullmatch(r"festival:[a-z0-9-]{5,67}",row["source"])
            and isinstance(row["slug"],str) and receipts.SLUG.fullmatch(row["slug"])
            and lineage.day(row["publishedAt"])<=lineage.day(row["firstConfirmedDay"])<=lineage.day(today),
            "Invalid retained public confirmation")


def build(previous, private, pages, git, data, head, seeds, today, *, checkpoint=None):
    now=lineage.day(today)
    snapshot=verified_snapshot(pages,git,data,head,today)
    if snapshot is None:
        return None
    as_of,blob,public,registered_receipts=snapshot
    require(private.get("schema")==lineage.SCHEMA
            and lineage.day(private["asOf"])<=now
            and lineage.day(private["snapshotDay"])<=min(as_of,lineage.day(private["asOf"]))
            and isinstance(private.get("rows"),list) and len(private["rows"])<=lineage.MAX_ROWS,
            "Invalid private lineage or reversed snapshot")
    pool,urls=pool_for(seeds)
    root_by_id={sid:lineage.digest(url) for url,sid in urls.items()}
    matches=defaultdict(list)
    seen=set()
    for row in private["rows"]:
        lineage.valid_row(row,private["asOf"])
        key=lineage.row_key(row)
        require(key not in seen,"Duplicate private proof")
        seen.add(key)
        if now-lineage.day(row["latestProofDay"])<timedelta(days=90):
            matches[row["editionDigest"]].append(row)
    retained={}
    if previous is not None:
        require(previous.get("schema")==SCHEMA and lineage.day(previous["asOf"])<=now
                and lineage.day(previous["snapshotDay"])<=min(as_of,lineage.day(previous["asOf"]))
                and isinstance(previous.get("rows"),list) and len(previous["rows"])<=MAX_ROWS,
                "Invalid previous public confirmations")
        seen_slugs=set()
        seen_ids=set()
        for row in previous["rows"]:
            validate_history(row,previous["asOf"])
            require(row["receiptId"] not in seen_ids and row["slug"] not in seen_slugs,
                    "Duplicate retained public confirmation")
            seen_ids.add(row["receiptId"])
            seen_slugs.add(row["slug"])
            if now-lineage.day(row["publishedAt"])<timedelta(days=90):
                retained[row["receiptId"]]=dict(row)
    current=Counter()
    current_matches=[]
    by_source=Counter()
    receipt_counts=Counter(r["slug"] for r in registered_receipts)
    retained_slugs={r["slug"]:k for k,r in retained.items()}
    for receipt in registered_receipts:
        rid,slug=receipt["receiptId"],receipt["slug"]
        if now-lineage.day(receipt["publishedAt"])>=timedelta(days=90):
            current["expired"]+=1
            continue
        row=public.get(slug)
        if (row is None or receipts.edition_digest(row)!=receipt["editionDigest"]
                or receipts.validation_digest(row)!=receipt["validationDigest"]):
            current["publicRowChangedOrMissing"]+=1
            continue
        candidates=matches.get(receipt["editionDigest"],[])
        if receipt_counts[slug]!=1 or len(candidates)>1:
            current["ambiguous"]+=1
            continue
        if not candidates:
            current["privateProofMissing"]+=1
            continue
        proof=candidates[0]
        if (proof["source"] not in pool or proof["slug"]!=slug
                or root_by_id[proof["source"]]!=receipt["rootDigest"]
                or proof["pageDigest"]!=receipt["pageDigest"]
                or proof["baseline"]!="absent"
                or not lineage.day(proof["baselineSnapshotDay"])<lineage.day(receipt["publishedAt"])
                or lineage.day(proof["firstProofDay"])>lineage.day(receipt["publishedAt"])):
            current["provenanceMismatchOrUncertainOrder"]+=1
            continue
        if slug in retained_slugs and retained_slugs[slug]!=rid:
            current["ambiguous"]+=1
            continue
        identity={"receiptId":rid,"source":proof["source"],"slug":slug,
                  "editionDigest":receipt["editionDigest"],"publishedAt":receipt["publishedAt"]}
        if rid in retained:
            require(all(retained[rid][k]==v for k,v in identity.items()),"Conflicting prior confirmation")
        else:
            retained[rid]={**identity,"firstConfirmedDay":today,"confirmedHeadBlobSha":blob}
            retained_slugs[slug]=rid
        current_matches.append((receipt,proof,row))
        current["exactPublishedMatches"]+=1
        by_source[proof["source"]]+=1
        # The catalogue is deployed; map visibility is a separate field.
        current["declaredMapVisible"]+=int(row.get("showOnMap") is True)
    require(len(retained)<=MAX_ROWS,"Confirmation capacity exceeded")
    try:
        attempt_matches=publication_attempts.build(private,checkpoint,current_matches,pool,today)
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
        # Optional attribution must not erase independent Pages confirmations.
        attempt_matches=publication_attempts.empty("invalid_private_linkage")
    return {"schema":SCHEMA,"asOf":today,"snapshotDay":as_of.isoformat(),"headBlobSha":blob,
            "rows":[retained[k] for k in sorted(retained)],
            "attemptMatches":attempt_matches,
            "latest":{"mode":"shadow","pagesAndGitAndPinnedHeadMatched":True,
                      "selectionApplied":False,"publicationAllowed":False,"sourceRewards":None,
                      "causalityProven":False,"publisherReceipts":len(registered_receipts),
                      "current":dict(sorted(current.items())),
                      "exactPublishedMatchesBySource":dict(sorted(by_source.items()))}}


def save(folder,pages,git,today,*,checkout=None):
    """Called only after ordinary live reference checks; no network access."""
    checkout=Path(checkout) if checkout is not None else Path(__file__).resolve().parents[1]
    head=read(checkout/"reviews/grossesondes-published-head.json")
    data=(checkout/"docs/grossesondes/festivals.json").read_bytes()
    if verified_snapshot(pages,git,data,head,today) is None:
        return False
    private_path=safe_path(folder,lineage.FILE)
    if not private_path.exists():
        return False
    seeds=load_indexes(read(Path(__file__).with_name("regional_festival_indexes.json")),include_shared=True)
    target=safe_path(folder,FILE)
    lock=safe_path(folder,FILE+".lock")
    fd=os.open(lock,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"w") as stream:
        fcntl.flock(stream,fcntl.LOCK_EX)
        try:
            transport=safe_path(folder,TRANSPORT_FILE)
            checkpoint=read(transport) if transport.exists() else None
        except (OSError,ValueError,TypeError):
            checkpoint=None
        result=build(read(target) if target.exists() else None,read(private_path),
                     pages,git,data,head,seeds,today,checkpoint=checkpoint)
        if result is None:
            return False
        shadow.atomic_json(target,result)
    return True
