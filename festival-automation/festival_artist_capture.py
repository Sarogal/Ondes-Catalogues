"""Optional metadata extraction must never prevent festival monitoring."""
from pathlib import Path
import sys

ROOT = str(Path(__file__).resolve().parents[1])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from automation.concerts import festival_live_artists as live


def capture(state, html, url, festival, today):
    try:
        rows = live.collect(html, url, festival, today)
        if rows:
            state[live.FIELD] = live.merge(state.get(live.FIELD, []), rows, today)
        return len(rows)
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
        return 0


def hellfest_batch(state, festival, today):
    from automation.concerts.hellfest_artist_research import batch
    from scripts.grossesondes_linked_stage_roster_audit import browser_fetcher
    from scripts.grossesondes_official_browser_probe import rendered_html, BrowserEvidenceError
    return batch(state, festival, today, browser_fetcher(rendered_html, BrowserEvidenceError))
