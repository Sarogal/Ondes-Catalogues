"""Compare the public, licensed Hellfest reviews without private data.

Only counts are emitted. Nominal overlap is not identity confirmation.
"""
import argparse
import json
from pathlib import Path

from automation.concerts.festival_music_encyclopedia import name_key
from automation.concerts.licensed_hellfest_nominations import nominations
from scripts.music_historical_review_novelty import review_names, read
from scripts import music_hellfest_archive_review_2010s as pinned


def compare(early, later):
    early_rows = nominations(early)  # verifies the exact previously reviewed artifact
    if (later.get("source") != pinned.SOURCE
            or later.get("sourceSha256") != pinned.HTML_SHA256
            or later.get("excludedTables") != list(pinned.EXCLUDED)):
        raise ValueError("Unexpected later review")
    review_names(later)  # validates review-only envelope and names
    expected_dates = set(pinned.probe.EDITIONS_2010S)
    if {(r["startDate"], r["endDate"]) for r in later["editions"]} != expected_dates:
        raise ValueError("Incomplete later edition set")
    a = {name_key(n) for row in early_rows for n in row["lineup"]}
    b = {name_key(n) for row in later["editions"] for n in row["lineup"]}
    return {"schema": "grossesondes.music.hellfest-cross-decade-counts.v1",
            "earlierEditoriallyEligibleNames": len(a), "laterRawDistinctNames": len(b),
            "nominalOverlap": len(a & b), "laterAbsentFromEarlier": len(b - a),
            "combinedDistinctNames": len(a | b), "laterRequiresEditorialReview": True,
            "publicationAllowed": False, "approvalsProposed": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--earlier", type=Path, required=True)
    parser.add_argument("--later", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = compare(read(args.earlier), read(args.later))
    except (OSError, ValueError, UnicodeError, KeyError, TypeError, RecursionError):
        raise SystemExit("Cross-decade review held; no names or writes")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
