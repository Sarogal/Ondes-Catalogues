"""Reuse the private artist-genre preflight's existing HTTP responses.

No extra HTTP operation, image download, public output or event authority.
The private report owns the URL observations; the genre result stays unchanged.
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import artist_encyclopedia as artists
import artist_genre_preflight as preflight
import music_logo_source_discovery as logos
import music_visual_reference_inventory as inventory
from scripts import music_international_admission_registry as international_registry


def build(sources, catalogue, today, *, fetch=preflight.discover.download,
          robots=preflight.discover.robots_allow, limit=6, scan_slot=0, prior=None):
    """Run the existing genre preflight once and enrich its private report."""
    # Only exact manifest artist page responses, never arbitrary bio links.
    requested = {row["url"] for row in sources["sources"]
                 if isinstance(row, dict) and row.get("enabled") is True
                 and row.get("sourceRole") == "artist_official"
                 and isinstance(row.get("url"), str)}
    pages = {}

    def reuse(url, **kwargs):
        page, actual_url = fetch(url, **kwargs)
        if (url in requested and actual_url == url and isinstance(page, str)
                and 0 < len(page) <= 900_000 and len(pages) < 12):
            pages[url] = page
        return page, actual_url

    report = preflight.build(sources, catalogue, today, fetch=reuse, robots=robots,
                             limit=limit, scan_slot=scan_slot, prior=prior)
    state = prior.get("visualReferences") if isinstance(prior, dict) else None
    if state is None:
        state = inventory.empty()
    try:
        # Validate previous visual memory before any transition. Only current,
        # independently qualified artists may contribute observations.
        inventory.validate(state)
        encyclopedia = artists.build(catalogue, sources, today, official=report)
        international = international_registry.empty()
        selection = logos.plan(encyclopedia, international, today=today)
        observations = []
        for task in selection["tasks"]:
            url = task["sourcePage"]
            if url not in pages:
                continue
            try:
                observations.extend(logos.official_logo_candidates(
                    encyclopedia, international, artist_id=task["artistReference"],
                    actual_url=url, html=pages[url], today=today))
            except (ValueError, TypeError, KeyError, RecursionError):
                continue
        result = inventory.add(state, observations, encyclopedia=encyclopedia,
                               international=international, today=today)
        active = inventory.active_references(result, encyclopedia=encyclopedia,
                                             international=international, today=today)
        # Removal of a manifest source disables its old URL observations too.
        active = [row for row in active if row["sourcePage"] in
                  encyclopedia["artists"][row["artistReference"]]["officialSourceUrls"]]
        counts = inventory.coverage({**inventory.empty(), "references": active})
        report.update(visualReferences=result, visualReferenceCounts=counts,
                      visualReferenceOutcome="refreshed")
    except (ValueError, TypeError, KeyError, RecursionError):
        # Logo research is optional and cannot invalidate genre discovery.
        # Preserve old private memory but never report unverified active counts.
        report.update(visualReferences=state, visualReferenceOutcome="held")
    return report
