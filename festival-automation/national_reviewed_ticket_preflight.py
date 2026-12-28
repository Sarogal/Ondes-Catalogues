"""Private selector for the reviewed institution/ticket Publisher route.

Reuse existing bounded observations, never collect a new page or promote a
private artist list. A stable concordance observed on distinct days only
nominates a sanitized row for independent Publisher recheck.
"""
import argparse
from datetime import date, datetime
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

from curated_future_lead_watch import load_leads
from curated_future_review import valid_observation
from curated_corroboration import configured_sources, valid_secondary
from curated_ticket_pair import matching_day_bills

SCRIPTS = str(Path(__file__).resolve().parents[1] / "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
from grossesondes_reviewed_ticket_edition import REVIEWED, private_proposal, conflicts_with_catalogue


def proposals(leads, state, catalogue, history, today):
    if (state.get("schema") != "grossesondes.source-watch.v1"
            or catalogue.get("schema") != 1 or history.get("schema") != 2
            or not isinstance(catalogue.get("festivals"), list)
            or not isinstance(history.get("knownFestivals"), list)):
        raise ValueError("Invalid reviewed ticket preflight input")
    primary = state.get("curated_future_lead_observations", {})
    secondary = state.get("curated_corroboration_observations", {})
    result = []
    for lead in leads:
        spec = REVIEWED.get(lead["id"])
        if spec is None or any(lead.get(k) != v for k, v in spec["lead"].items()):
            continue
        a = primary.get(lead["id"])
        if not valid_observation(lead, a, today):
            continue
        witnesses = [s for s in configured_sources(leads) if s["lead"] == lead["id"]
                     and s["url"] == spec["institution"] and s["role"] == "INSTITUTION"]
        if len(witnesses) != 1:
            continue
        src = witnesses[0]
        b = secondary.get(src["id"])
        if (not valid_secondary(src, b, today) or not b["date_seen"] or not b["city_seen"]
                or b["possible_cancellation"] or a["lastSeen"] == b["observed_at"]):
            continue
        # Exact agreement across distinct observed dates. This is not a
        # claim of independent publishers, and neither list enters the patch.
        match = matching_day_bills(lead, src["url"], a.get("day_bill_review_only"),
                                   b.get("institution_day_bill_review_only"))
        if match is None:
            continue
        row = private_proposal(lead["id"], today)
        if row and not conflicts_with_catalogue(row, catalogue["festivals"], history["knownFestivals"]):
            result.append(row)
    return result


def append(folder, catalogue, history, leads, state, today):
    rows = proposals(leads, state, catalogue, history, today)
    if not rows:
        return 0
    from grossesondes_archived_html_intake import latest_patch, atomic_json
    patch = latest_patch(folder, date.fromisoformat(today))
    occupied = {r.get("slug") for r in patch["additions"] if isinstance(r, dict)}
    count = 0
    for row in rows:
        if len(patch["additions"]) >= 100 or row["slug"] in occupied:
            continue
        patch["additions"].append(row)
        occupied.add(row["slug"])
        count += 1
    if count:
        patch["generated_at"] = today
        atomic_json(folder / ("patch-" + today + ".json"), patch)
    return count


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--intake", required=True, type=Path)
    parser.add_argument("--catalog", required=True, type=Path)
    parser.add_argument("--history", required=True, type=Path)
    args = parser.parse_args()
    today = datetime.now(ZoneInfo("Europe/Paris")).date().isoformat()
    def read(path):
        return json.loads(path.read_text(encoding="utf-8"))
    leads = load_leads(read(Path(__file__).with_name("curated_future_leads.json")))
    n = append(args.intake, read(args.catalog), read(args.history), leads,
               read(args.intake / "source-watch-state.json"), today)
    print("Reviewed ticket pairs: private_additions=" + str(n) + ", direct_publications=0")


if __name__ == "__main__":
    main()
