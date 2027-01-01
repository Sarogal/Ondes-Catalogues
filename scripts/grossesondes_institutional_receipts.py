"""Non-authorizing receipts for independently accepted institutional editions.

Only the existing trusted Publisher records these in the same Git commit as
the public calendar and its pinned head. A local candidate or preview is NOT
a publication. No private URLs, dossiers, HTML, or unaccepted proposals enter
the journal. The journal is an observer, never an input to admission.
"""
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
import json
import re

SCHEMA = "grossesondes.institutional-publication-receipts.v1"
KEY = "institutionalPublicationReceipts"
MODE = "institutional-visible-edition.v1"
FIELDS = ("slug", "name", "source", "officialSite", "startDate", "endDate")
PROOF_KEYS = {"slug", "rootDigest", "pageDigest", "editionDigest", "validationDigest"}
RECEIPT_KEYS = PROOF_KEYS | {"publishedAt", "publishedBlobSha", "previousBlobSha", "receiptId"}
HEX = re.compile(r"[0-9a-f]{64}")
BLOB = re.compile(r"[0-9a-f]{40}")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*-20[2-4][0-9]")
MAX_RECEIPTS = 10000


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(value):
    # Same canonical serialization as the private regional lineage.
    return sha256(json.dumps(value, sort_keys=True).encode("utf-8")).hexdigest()


def edition_digest(row):
    return digest({k: row.get(k) for k in FIELDS})


def validation_digest(row):
    return digest({k: row.get(k) for k in ("status", "sourceConfidence", "verificationStatus", "lastVerified")})


def day(value):
    result = date.fromisoformat(value)
    require(result.isoformat() == value, "Invalid publication date")
    return result


def proof_valid(proof):
    require(isinstance(proof, dict) and set(proof) == PROOF_KEYS
            and isinstance(proof["slug"], str) and SLUG.fullmatch(proof["slug"])
            and all(isinstance(proof[k], str) and HEX.fullmatch(proof[k])
                    for k in ("rootDigest","pageDigest","editionDigest","validationDigest")), "Invalid proof receipt")


def accepted_proof(proposal, verified):
    """Call only AFTER the independent institutional stage accepted the row."""
    evidence = proposal.get("evidence")
    require(proposal.get("proofMode") == MODE and isinstance(evidence, list)
            and len(evidence) == 3 and all(isinstance(x, str) for x in evidence)
            and proposal.get("originSlug") == evidence[0]
            and verified.get("source") == evidence[2]
            and verified.get("officialSite") == evidence[2]
            and edition_digest(proposal) == edition_digest(verified), "Unbound accepted proof")
    result = {"slug": verified["slug"], "rootDigest": digest(evidence[0]),
              "pageDigest": digest(evidence[1]), "editionDigest": edition_digest(verified),
              "validationDigest": validation_digest(verified)}
    proof_valid(result)
    return result


def validate_receipt(receipt, as_of):
    require(isinstance(receipt, dict) and set(receipt) == RECEIPT_KEYS, "Invalid stored receipt")
    proof_valid({k: receipt[k] for k in PROOF_KEYS})
    require(isinstance(receipt["publishedBlobSha"], str) and BLOB.fullmatch(receipt["publishedBlobSha"])
            and isinstance(receipt["previousBlobSha"], str) and BLOB.fullmatch(receipt["previousBlobSha"])
            and receipt["publishedBlobSha"] != receipt["previousBlobSha"]
            and day(receipt["publishedAt"]) <= as_of
            and receipt["receiptId"] == digest({k:v for k,v in receipt.items() if k != "receiptId"}),
            "Invalid stored publication binding")


def rows(calendar):
    require(isinstance(calendar, dict) and calendar.get("schema") == 1
            and isinstance(calendar.get("festivals"), list)
            and len(calendar["festivals"]) <= 3000, "Invalid published calendar")
    indexed = {}
    for row in calendar["festivals"]:
        require(isinstance(row, dict) and isinstance(row.get("slug"), str)
                and row["slug"] not in indexed, "Invalid or duplicate edition")
        indexed[row["slug"]] = row
    return indexed


def advance(previous_head, new_head, previous_calendar, candidate, proofs):
    """Return bounded observational journal for an authorized changed generation.

    Caller has already verified the previous head, and will commit this journal
    with the new pinned head + exact calendar bytes. A failed push leaves no
    persisted receipt. This function does not publish or grant eligibility.
    """
    now = day(new_head["generatedAt"])
    before_day = day(previous_head["generatedAt"])
    old_blob, new_blob = previous_head["currentBlobSha"], new_head["currentBlobSha"]
    require(before_day <= now and BLOB.fullmatch(old_blob) and BLOB.fullmatch(new_blob)
            and old_blob != new_blob, "Invalid publication transition")
    before, after = rows(previous_calendar), rows(candidate)
    require(previous_calendar.get("generatedAt") == previous_head["generatedAt"]
            and candidate.get("generatedAt") == new_head["generatedAt"]
            and len(before) == previous_head["calendarCount"]
            and len(after) == new_head["calendarCount"], "Calendar/head mismatch")
    old = previous_head.get(KEY)
    results = {}
    seen = set()
    if old is not None:
        require(isinstance(old, dict) and set(old) == {"schema","headBlobSha","asOf","receipts"}
                and old["schema"] == SCHEMA and old["headBlobSha"] == old_blob
                and day(old["asOf"]) == before_day
                and isinstance(old["receipts"], list) and len(old["receipts"]) <= MAX_RECEIPTS,
                "Invalid previous receipt journal")
        for receipt in old["receipts"]:
            validate_receipt(receipt, before_day)
            rid = receipt["receiptId"]
            require(rid not in seen, "Duplicate previous receipt")
            seen.add(rid)
            if now - day(receipt["publishedAt"]) < timedelta(days=90):
                results[rid] = dict(receipt)
    require(isinstance(proofs,list) and len(proofs)<=100, "Invalid accepted proof list")
    for proof in proofs:
        proof_valid(proof)
    counts = Counter(p["slug"] for p in proofs)
    retained_slugs = {r["slug"] for r in results.values()}
    for proof in proofs:
        slug = proof["slug"]
        row = after.get(slug)
        # Exact new row, not already published, not a held/modified/ambiguous
        # identity. A receipt must not be manufactured from a preview.
        if (counts[slug] != 1 or slug in before or slug in retained_slugs or row is None
                or edition_digest(row) != proof["editionDigest"]
                or validation_digest(row) != proof["validationDigest"]):
            continue
        receipt = {**proof, "publishedAt": now.isoformat(),
                   "publishedBlobSha": new_blob, "previousBlobSha": old_blob}
        receipt["receiptId"] = digest(receipt)
        results[receipt["receiptId"]] = receipt
    require(len(results) <= MAX_RECEIPTS, "Receipt capacity exceeded")
    return {"schema":SCHEMA,"headBlobSha":new_blob,"asOf":now.isoformat(),
            "receipts":[results[k] for k in sorted(results)]}
