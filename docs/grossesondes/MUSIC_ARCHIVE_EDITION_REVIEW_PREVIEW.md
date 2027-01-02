# Historical archive edition review preview — observation only (2027-01-02)

This is the first executable piece of the P0 edition-validation design.
It consumes existing private collector checkpoints, exact committed public
archive inputs and approved source readers without any network transport,
writes, admission authority or workflow integration. It is not a new
production collector, a per-artist genre reviewer or an admission engine.

## Evidence work units

One current past festival/year/source snapshot is a work unit. The source URL,
reader, observation date, document digest, ordered roster digest, candidate
date pairs with their existing source URLs, and per-label reason are retained
in optional private details. No new date or external identity is inferred.
The strongest opportunity per normalized nominal reference is counted once,
separately from label occurrences. Existing editorial admissions remain
unchanged, regardless of enrichment. An exact label from a different host
in the same uniquely dated edition is a candidate for independent source
review, not proof of independence, identity, performance or admission.
A distinct hostname can still belong to the same organizer or copy a roster.
Obvious host aliases and subdomains are not separate evidence.

Hold multiple current pages for one edition, conflicting date pairs, held
or ambiguous snapshots, not-past editions, placeholders and ambiguous
credits/folded spellings. Cancellation and other festival/year observations
cannot establish the relevant edition. A missing exact date pair is a work
item under the current dated archive contract, not evidence that an artist
is out of scope. An official year-only archive may later use a separately
validated year-scoped gate if that contract is explicitly approved;
never invent dates. Review source families and editions, not artist genre.
No candidate in this preview can enter editorial membership by itself.

## Reproduce

On authenticated local Git checkouts of both repositories, choose exact
commits. This command only reads fixed blobs; caller-selected commits are
not proof of trust or authority. By default stdout has aggregates only:

```sh
python -m scripts.music_archive_edition_review_preview \
  --public-repo /path/to/Ondes-Catalogues --public-commit PUBLIC_SHA \
  --private-repo /path/to/GrossesOndes --private-commit PRIVATE_SHA \
  --as-of 2027-01-02
```

Add `--private-details` only for local protected output; never place it in
a public log or public Git commit. The summary avoids materializing the
per-label output. Existing collectors and admission gates are unchanged.

## Replay of real natural collection (2 January)

Public baseline `3124704538c6138fa4140fabd1fee9ebd4b79591`; relevant
local validator/config files matched the public Git blobs. Replayed the
latest private archive checkpoint (same blob as earlier 2 January audit),
using existing reviewed archive membership, with no external requests.
Private source identifiers and artist names are intentionally omitted.

| Measure | Count |
|---|---:|
| Current past editions | 18 |
| Label occurrences | 910 |
| Distinct stable nominal references | 650 |
| References already admitted by the festival/editorial archive authority | 485 |
| References without an exact dated edition mapping in this corpus | 164 |
| References held for label review | 1 |
| Distinct pending edition corroboration candidates | 0 |
| New admissions | 0 |

714 occurrences match existing editorial references, 195 lack a dated
mapping and one requires label review. The previous all-source nominal
overlap metric (486) used the combined authority including Concerts and
international sources; it is not the same metric as the 485 archive/manual
members counted here. The difference is not a lost admission.

Next: validate or acquire edition-date evidence using existing approved
sources and natural network budgets, or prepare a reviewed year-scoped
contract. Then preview a source/edition coverage manifest with explicit
exclusions and pinned evidence. No new live admissions during observation.
