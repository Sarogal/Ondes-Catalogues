# Artist metadata from official festival sources

Purpose: improve concert discovery and future recognition of artist names and
logos on posters. This is a private research tool, not a public artist directory.

The same official festival page should feed edition/lineup discovery and the
music memory. Keep the asserted artist name, individual style, origin, source
URL, edition, observation date, and any explicitly identified artist logo URL.
Never infer a group's style from the general festival style or stage. Do not
classify a festival emblem, poster, band photo, or unspecified image as a logo.

## First implementation

- `festival_artist_evidence.py` validates source-attributed observations and
  parses the counted artist/country/genre announcements of the Motocultor.
  Its HTML parser accepts a previously fetched page; it makes no HTTP requests.
- The dedicated committed review registry contains 49 individual observations
  from the two official Motocultor 2025 announcements, not article prose.
- Existing private encyclopedia refreshes load this registry alongside the
  reviewed archives and manual profiles. 42 observations match an exact
  archived name in the same edition. Seven stay unlinked for review.
- Keep the literal festival genre and origin labels: composite genres and
  changing styles must not be silently flattened or rewritten.
- Never overwrite manual facts, establish an external identity, or approve
  an event from this evidence. An exact same-edition match attaches evidence
  to a festival name only. The existing membership rule and future concert
  research are unchanged.
- Explicit logo URLs are hints only. Acquisition, identity validation, image
  integrity, provenance, rights and private-use protections belong to the
  existing visual pipeline. No image was collected by this first lot.

## Next integration

Reuse the existing festival reader's downloaded pages and the same validated
source observations. Add adapters for Hellfest artist cards, further
Motocultor announcements, and other explicitly trusted specialized festivals.
Keep the source allowlist and edition checks; record unmatched or conflicting
observations for diagnosis. Use the existing protected orchestration and
shared network/commit limits to persist automatic observations. Do not add a
parallel unbounded crawler. Connect artist-specific logo hints to the private
visual eligibility and acquisition controls before using them on posters.
