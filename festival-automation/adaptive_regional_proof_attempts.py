"""Private association of an institutional lineage with a measured first lead.

A match describes provenance, not a causal publication or a source reward.
Historical matches persist, but current eligibility is rechecked against both
ledgers. Never infer a first-discovery attempt for a pre-existing lineage.
"""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

import adaptive_regional_discovery_links as discovery
from adaptive_regional_checkpoint import SCHEMA as CHECKPOINT_SCHEMA, validated_rows
from automation.common import adaptive_source_shadow as shadow

SCHEMA = "grossesondes.festival.adaptive-regional-proof-attempts.v1"
FIELDS = discovery.FIELDS | {"lineageKey", "editionDigest", "proofDigest", "firstProofDay"}


def day(value):
    parsed = date.fromisoformat(value)
    shadow.require(parsed.isoformat() == value, "Invalid date")
    return parsed


def ref(row):
    return {k: row[k] for k in discovery.FIELDS}


def valid_record(row, today):
    shadow.require(isinstance(row, dict) and set(row) == FIELDS
                   and all(isinstance(row[k], str) and discovery.HEX.fullmatch(row[k])
                           for k in ("lineageKey", "editionDigest", "proofDigest", "pageDigest",
                                     "detailDigest", "titleDigest"))
                   and isinstance(row["source"], str) and isinstance(row["method"], str)
                   and shadow.timestamp(row["when"]) == row["when"]
                   and datetime.fromisoformat(row["when"]).astimezone(discovery.PARIS).date()
                   == day(row["firstSeen"]) < day(row["firstProofDay"]) <= today,
                   "Invalid proof-attempt history")


def verified_discoveries(checkpoint, today):
    if checkpoint is None or "discoveryLinks" not in checkpoint:
        return None
    shadow.require(checkpoint.get("schema") == CHECKPOINT_SCHEMA, "Unknown regional checkpoint")
    ledger = checkpoint["ledger"]
    ledger_day = day(ledger["asOf"])
    shadow.require(ledger_day <= today and isinstance(ledger.get("rows"), list)
                   and len(ledger["rows"]) <= shadow.MAX_ROWS, "Invalid transport ledger")
    canonical = shadow.merge(None, ledger["rows"], ledger_day)
    shadow.require(canonical == ledger, "Noncanonical transport ledger")
    validated_rows(ledger)
    attempts = {discovery.attempt_key(r): r for r in ledger["rows"]}
    observed = checkpoint["discoveryLinks"]
    shadow.require(observed.get("schema") == discovery.SCHEMA and isinstance(observed.get("rows"), list)
                   and len(observed["rows"]) <= discovery.MAX_ROWS, "Invalid discovery ledger")
    seen, by_detail = set(), defaultdict(list)
    for row in observed["rows"]:
        discovery.valid(row, attempts)
        key = discovery.key(row)
        shadow.require(key not in seen and day(row["firstSeen"]) <= today, "Duplicate or future discovery")
        seen.add(key)
        if today - day(row["firstSeen"]) < timedelta(days=90):
            by_detail[row["detailDigest"]].append(row)
    return by_detail


def matches(lineage, record):
    return (lineage["source"] == record["source"]
            and lineage["pageDigest"] == record["pageDigest"]
            and lineage["editionDigest"] == record["editionDigest"]
            and lineage["firstProofDay"] == record["firstProofDay"])


def bind(previous, current, witnesses, new_keys, checkpoint, pool, today):
    now = day(today)
    observed = verified_discoveries(checkpoint, now)
    prior = previous or {"schema": SCHEMA, "rows": []}
    shadow.require(prior.get("schema") == SCHEMA and isinstance(prior.get("rows"), list)
                   and len(prior["rows"]) <= discovery.MAX_ROWS, "Invalid proof-attempt ledger")
    records, seen = {}, set()
    for record in prior["rows"]:
        valid_record(record, now)
        key = record["lineageKey"]
        shadow.require(key not in seen, "Duplicate retained proof-attempt origin")
        seen.add(key)
        if now - day(record["firstSeen"]) >= timedelta(days=90):
            continue
        if key in current:
            shadow.require(matches(current[key], record), "Conflicting retained lineage")
            records[key] = dict(record)

    if observed is not None:
        for key in sorted(new_keys):
            witness = witnesses[key]
            lineage = current[key]
            candidates = observed.get(witness["detailDigest"], [])
            if len(candidates) != 1:
                continue
            lead = candidates[0]
            if (lead["source"] != lineage["source"] or lead["pageDigest"] != lineage["pageDigest"]
                    or lead["titleDigest"] != witness["titleDigest"]
                    or lead["firstSeen"] != witness["firstSeen"]
                    or not day(lead["firstSeen"]) < day(lineage["firstProofDay"])):
                continue
            record = {**lead, "lineageKey": key, "editionDigest": lineage["editionDigest"],
                      "proofDigest": witness["proofDigest"], "firstProofDay": lineage["firstProofDay"]}
            valid_record(record, now)
            records[key] = record

    # A prior match remains in history, but a second detail/edition/slug claim
    # or a changed proof can no longer qualify for exclusive current attribution.
    editions = Counter(r["editionDigest"] for r in current.values())
    slugs = Counter(r["slug"] for r in current.values())
    detail_claims = Counter(r["detailDigest"] for r in records.values())
    prior_conflicts = prior.get("conflictedLineageKeys", [])
    shadow.require(isinstance(prior_conflicts, list) and len(prior_conflicts) <= discovery.MAX_ROWS
                   and all(isinstance(k, str) and discovery.HEX.fullmatch(k) for k in prior_conflicts)
                   and len(set(prior_conflicts)) == len(prior_conflicts), "Invalid retained proof conflicts")
    conflicts = set(prior_conflicts) & set(records)
    eligible = []
    for key, record in sorted(records.items()):
        lineage = current[key]
        candidates = observed.get(record["detailDigest"], []) if observed is not None else []
        witness = witnesses.get(key)
        changed = witness is not None and any(witness[k] != record[k] for k in
                                              ("detailDigest", "titleDigest", "firstSeen", "proofDigest"))
        if changed or len(candidates) > 1 or editions[lineage["editionDigest"]] > 1 or slugs[lineage["slug"]] > 1 or detail_claims[record["detailDigest"]] > 1:
            conflicts.add(key)
        if (key not in conflicts and len(candidates) == 1 and candidates[0] == ref(record)
                and lineage["source"] in pool and lineage["baseline"] == "absent"
                and editions[lineage["editionDigest"]] == slugs[lineage["slug"]]
                == detail_claims[record["detailDigest"]] == 1):
            eligible.append(key)
    shadow.require(len(records) <= discovery.MAX_ROWS, "Proof-attempt capacity exceeded")
    return {"schema": SCHEMA, "rows": [records[k] for k in sorted(records)],
            "eligibleLineageKeys": eligible, "conflictedLineageKeys": sorted(conflicts),
            "checkedAgainstDiscoveryLedger": observed is not None,
            "sourceRewards": None, "selectionApplied": False, "publicationAllowed": False}
