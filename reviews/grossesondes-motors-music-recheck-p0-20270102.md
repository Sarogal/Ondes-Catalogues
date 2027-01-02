# Motors P0 — offline recheck queue rehearsal (2027-01-02)

Observation hold through 15 January. No production integration, collection,
publication, editorial state change, workflow change or feature activation.

## Read-only findings

Public main 3124704538c6138fa4140fabd1fee9ebd4b79591 and one pinned private
main snapshot: 461 public concerts, 3,101 registry observations, 6,389 admitted
references in the current private authority projection. The existing funnel
report has 1,192 musical blockers but was generated at a 458-event baseline.

A separate nominal diagnostic (future pending rows, exact URL/date exclusions
against current public events and signed approvals, NFKC case-normalized
observed performer names against admitted name buckets) found 1,178
genre_unknown rows, 93 nominal matches without candidate cancellation/duplicate
flags, 3 likely already-published date/venue/artist matches, and 72 remaining
rows with only singleton admitted buckets and no such likely published match.
69 provisional date/city/venue/first matched performer groups; 54 distinct
matched names. 28 of the 72 rows flag new venues and only 3 declare official
detail found. These are review leads, not verified identities or approvals.
The diagnostic is not a full replay of NameIndex or the original funnel,
nor proof of external requests saved. Private rows and private revision IDs
must not enter public logs or the repository.

## Existing operational limits

- Registry funnel is diagnostic and counts the missing genre before other
  obstacles. It is not a publisher authorization path.
- Publisher currently accepts authenticated encyclopedia proofs only in the
  dynamic existing-venue proof family; archive/editorial proof requires a
  reviewed profile binding with official site or external ID and MusicGroup.
  Historical archive name hints alone do not prove identity. The durable
  shadow path remains strictly diagnostic.
- The five Nimes examples remain genre_unknown, newVenueToReview=true,
  officialDetailFound=false and only one stable observation. The venue is not
  present in the public concert catalogue. Musical scope is not the sole gate.
- No changes to these rules during the observation.

## Consumer design dependency

Encyclopedia draft PR #1831 documents proposed
grossesondes.music.admission-feed.v1: content-addressed, sharded, authenticated
private snapshots, explicit revocations, reviewed aliases, separate admission
and identity results, and collision blockers. Reuse its final reader/contract;
do not reimplement authority. This draft contains only a pure, internal queue
rehearsal with mock already-resolved inputs, not a feed parser or security
boundary. It never writes receipts or grants event permission.

Tests exercise the five Nimes fixtures, solo artists without enrichment,
unknown support acts without loss of lineup, ambiguous Assassin, revocation,
new admission, repeated observations, cancelled/duplicate/festival-overlap
holds, date priority, cap and stale authority. All identity decisions in
these tests are synthetic. They do not prove real Nimes performer identities
or actual publisher compatibility.

## Next stages (not activated)

1. Confirm producer schema and identity-evidence contract, independently test
   manifest/shards, collision parity, revocation and stale handling.
2. Connect verified outputs to the shadow queue; compute tokens from
   event observation + relevant artist decisions, not global revision alone.
   Persist bounded receipts privately only after a completed review; handle
   timeouts separately. Re-evaluate newly admitted and revoked identities.
3. Rehearse real public/private snapshots without network and without writes.
   Keep every existing event gate, venue checks, source authority, aliases,
   deduplication, full bill, cancellations and editorial protections.
4. Add consumer/publisher replay tests to Concerts and Festivals, including
   real new-location and alternate-URL duplicate paths. Measure avoided genre
   requests via actual calls against the same cohort and budget, not names.
5. No workflow integration or merge during observation; after explicit
   approval, bounded reversible pilot on natural cycles with existing caps.
