# P0 — Shared musical admission authority (design, not active)

Observation hold: 1–15 January 2027. This proposal does not activate a workflow,
amend an editorial registry, change budgets, or authorize events.

## Archive validation

1. Preserve existing content-pinned edition and licensed-artifact gates.
   The current festival trust policy describes future event scope candidates
   and has admissionAllowed=false; it must not be switched into an archive
   authority. It is not the reason 1755 historical references are pending.
2. Maintain a distinct, versioned editorial registry of specialized festivals
   and explicitly reviewed archive reader/source families. A domain or slug
   alone grants no authority. The trust record must specify the source
   structure, exact edition scope, provenance and excluded categories.
3. On existing natural collection slots, retain immutable document digest,
   exact URL, extraction rule/version, edition dates, observation date,
   normalized and original names, and extraction warnings. For a known
   year, map to exactly one verified edition/date pair; never guess dates.
4. Offline compare the extracted roster with independently sourced edition
   evidence (or a separately editorially approved complete official roster
   reader). Only exact, unambiguous labels with preserved provenance are
   eligible. Hold conflicting snapshots, date/source mismatches, cancellations,
   non-musical acts, ambiguous credits and extraction errors; retain their
   specific reason. A partial confirmation covers only the confirmed subset.
   Review the source/edition, not individual artist genre. A new/changed
   source structure or conflicting evidence requires explicit review.
5. Produce a deterministic proposed edition manifest: source digests,
   approved label set and exclusion reason codes; never commit live
   admissions from the collector. During observation keep preview only.
   After explicit activation, existing admission authority may consume
   a separately approved manifest; write with base revision CAS, append
   proof and verify readback. Missing genre, country, logo or external ID
   is not an admission blocker. Preserve prior reviewed rows and manual
   evidence; revocations require explicit reason and proof.
6. Re-run the historical audit after each verified change; report actual
   durable ID differences, not counts of extracted names or nominations.
   Prioritize the 841 references with an edition already partly reviewed,
   then 112 missing edition reviews and 800 unreviewed festivals, using
   marginal coverage within existing source quotas. The 495 current
   programme names enter a separate source-scope/identity review queue.

## Current interfaces and distinction

`music_admission_authority.build` is the current private authority projection
(schema grossesondes.music.admission-authority.v1); it contains name buckets,
reviewed identity links, unresolved names and coverage. It is embedded in
the private artist encyclopedia, not yet a standalone incremental feed.
`music_common_name_index.NameIndex.lookup` already revalidates the committed
archive membership independently of genres and protects folded collisions
and historic spellings. Its conservative results are not identical to the
coverage audit of the authority projection. Consumers must never convert
a nominal reference or a singleton into proof of an event or external ID.

## Proposed read contract for Concerts and Festivals

Private, authenticated content-addressed snapshots only. No public page,
event approval, event validation or publication in this repository change.

Manifest schema `grossesondes.music.admission-feed.v1`:
- schema, normalizationVersion, revision (SHA256 canonical manifest payload),
  previousRevision, generatedAt, sourceCommit vector (public/private),
  eventPublicationAllowed=false, counts, shard descriptors (id, SHA256, bytes,
  record count). Version both normalization and schema; unknown versions hold.
- Record key typed (source, reference) stable independently of spelling;
  canonical internal ID if a reviewed equivalence exists, never invented for
  ambiguous cases. Normalized name, original name, reviewed aliases only,
  observed spellings separately. Explicit status included / revoked, proof
  type, proof pointer and immutable source digest, reviewedAt, optional
  external IDs and identity status unresolved / reviewed / ambiguous.
  Revocation tombstone includes target, reason, reviewedAt and evidence.
  Missing enrichment is allowed. No raw bios, images or unrelated memory.
- Separate bucket shards keyed by normalization of the query; include all
  collision blockers (including known-not-admitted and retired historical
  spellings as blockers, not encyclopedia membership). Lookup never picks
  an unresolved homonym. Reviewed identity links include complete reference
  set; incomplete/mismatched link holds. Return musicalAdmissionStatus
  separately from identityStatus, always eventPublicationAllowed=false.
- Stable SHA256-prefix sharding (proposed 256) by typed reference and query
  key respectively; immutable blobs and small current manifest. Reader
  compares revision and descriptor hashes, downloads only changed shards,
  checks digests/schema/counts, then atomically swaps complete view.
  On missing/corrupt shard, skipped revisions, rollback or invalid
  revocation hold the new view and report stale authority; do not silently
  apply partial updates or treat deleted row as revocation. Explicit
  tombstones persist until all supported readers can reconcile.
- On first load or incompatible revision use full verified snapshot;
  subsequently compare manifest only and fetch changed content. Store
  prior manifest and shard cache privately; no service requests for artist
  genre needed to use validated admission. Separate existing event and
  identity controls remain in the Motors project.

Implementation acceptance: deterministic bytes, collision parity with the
current strict NameIndex, verified evidence pointers and revocation tests,
idempotence, no deletion without tombstone, interrupted write/retry,
tamper/stale/reordered revisions, old reader compatibility, partial update,
large-registry measurement, independent producer/consumer integration.
Do not connect to production until a complete shadow replay is validated.
Current measured private encyclopedia file is 3,709,538 characters and
Festival research rows alone serialize to 9,324,201 characters compactly;
these are not projected feed sizes. Measure manifest/shard bytes, changed
shards, read time, storage and transfer before selecting shard count; no
promised performance improvement until replay. Keep the existing source
memories as the evidence authority and avoid duplicating raw evidence.

## Rollout proposal

Through 15 January: offline diagnostics, fixtures and shadow feed generation
on pinned snapshots, observe existing natural archive slots. No mass
admission or early activation. After explicit approval: one already
validated edition in shadow comparison, then bounded natural batches
and verified private readback; compare both motors in read-only mode first.
Rollback via previous version and disable feature without deleting editorial
data. Widen only after measured stability and explicit approval.
