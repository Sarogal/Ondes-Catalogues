"""Live read-only comparison for La Gare's official calendar feed."""
import argparse
import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import discover
import official_ics_review as ics
from triage import words

FEED = "https://aveclagare.org/agenda/ical/musiques-actuelles/"
AGENDA = "https://aveclagare.org/agenda/musiques-actuelles/"


def public_matches(report, catalogue):
    if catalogue.get("schemaVersion") != 1:
        raise ValueError("Invalid catalogue")
    venues = {v["id"]: v for v in catalogue["venues"]}
    result = []
    for row in report["rows"]:
        same_url, same_venue_date = [], []
        for event in catalogue["events"]:
            if event.get("date") != row["start"]["date"] or event.get("status") == "cancelled":
                continue
            if row["sourceUrl"] and row["sourceUrl"] in (event.get("officialUrl"), event.get("sourceUrl")):
                same_url.append(event["id"])
            venue = venues.get(event.get("venueId"), {})
            if (words(venue.get("city")) == "maubec"
                    and words(venue.get("name")) in ("la gare de coustellet", "gare de coustellet", "la gare")):
                same_venue_date.append(event["id"])
        result.append(dict(row, sameUrlDateHints=same_url, sameVenueDateHints=same_venue_date))
    return dict(report, rows=result, agenda=AGENDA, publicationAllowed=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalogue", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cache = {}
    if not discover.robots_allow(FEED, cache):
        raise SystemExit("Calendar source not permitted")
    text, final = discover.download(FEED, cap=ics.MAX_BODY)
    if final != FEED:
        raise SystemExit("Unexpected calendar redirect")
    report = ics.review(text, FEED, dt.datetime.now(ZoneInfo("Europe/Paris")).date())
    report = public_matches(report, json.loads(args.catalogue.read_text(encoding="utf-8")))
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write("\n")
    print(json.dumps({"totalEvents":report["totalEvents"], "futureReviewRows":len(report["rows"]),
                      "calendarTimezone":report["calendarTimezone"], "held":report["held"],
                      "sameUrlDateHints":sum(bool(r["sameUrlDateHints"]) for r in report["rows"]),
                      "sameVenueDateHints":sum(bool(r["sameVenueDateHints"]) for r in report["rows"]),
                      "publicationAllowed":False}))


if __name__ == "__main__":
    main()
