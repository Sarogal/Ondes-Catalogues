"""Offline, count-only comparison of historical review names to private memory.

A matching name is not an authenticated identity. An absent name is not a
new artist. No network, writes, admission, or publication.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

from automation.concerts.festival_music_encyclopedia import (
    SCHEMA, MAX_NAMES, date, name_key, stable_name_key,
)

REVIEW_SCHEMAS = {
    "grossesondes.music.historical-batch-review.v1",
    "grossesondes.music.licensed-historical-review.v1",
}
MAX_BYTES = 64_000_000


def review_only(value):
    return (isinstance(value, dict) and value.get("publicationAllowed") is False
            and type(value.get("approvalsProposed")) is int
            and value["approvalsProposed"] == 0)


def review_names(review):
    if (not review_only(review) or review.get("schema") not in REVIEW_SCHEMAS
            or review.get("requiresEditorialReview") is not True):
        raise ValueError("Invalid review-only contract")
    source = review.get("source")
    digest = review.get("sourceSha256")
    if not isinstance(source, str) or not isinstance(digest, str):
        raise ValueError("Missing review provenance")
    u = urlsplit(source)
    query = parse_qs(u.query)
    if ((u.scheme, u.netloc, u.path) !=
            ("https", "fr.wikipedia.org", "/w/index.php")
            or u.fragment or set(query) != {"oldid"}
            or len(query["oldid"]) != 1
            or not re.fullmatch(r"[1-9][0-9]{0,14}", query["oldid"][0])
            or not re.fullmatch(r"[0-9a-f]{64}", digest)):
        raise ValueError("Invalid review provenance")
    rows = review.get("editions")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 30:
        raise ValueError("Invalid edition inventory")
    by_edition = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid edition")
        start, end = date(row.get("startDate")), date(row.get("endDate"))
        labels = row.get("lineup")
        if (row.get("slug") != "hellfest" or not start or not end or start > end
                or row.get("source") != source
                or row.get("coverage") != "partial"
                or row.get("performanceVerified") is not False
                or not isinstance(labels, list) or not 1 <= len(labels) <= 1000):
            raise ValueError("Invalid review edition")
        key = (start, end)
        if key in by_edition or any(not name_key(label) for label in labels):
            raise ValueError("Duplicate edition or invalid name")
        ids = {stable_name_key(label) for label in labels}
        if len(ids) != len(labels):
            raise ValueError("Review contains duplicate names within edition")
        by_edition[key] = ids
    return by_edition


def compare(review, memory):
    if not review_only(memory) or memory.get("schema") != SCHEMA:
        raise ValueError("Invalid private research memory")
    names = memory.get("festivalNames")
    if not isinstance(names, dict) or len(names) > MAX_NAMES:
        raise ValueError("Invalid private name inventory")
    known = {}
    for key, row in names.items():
        if not isinstance(row, dict):
            raise ValueError("Invalid private name row")
        labels = row.get("observedNames")
        if (row.get("festivalNameId") != key or row.get("publicationAllowed") is not False
                or type(row.get("archived")) is not bool
                or not isinstance(labels, list) or not labels
                or any(not name_key(label) or stable_name_key(label) != key
                       for label in labels)):
            raise ValueError("Invalid private name provenance")
        known[key] = "historicalNameMatch" if row["archived"] else "currentNameMatch"
    def counts(keys):
        result = Counter(known.get(key, "absentFromFestivalMemory") for key in keys)
        return {"distinctNames": len(keys),
                **{k: result[k] for k in ("currentNameMatch", "historicalNameMatch",
                                           "absentFromFestivalMemory")}}
    by_edition = review_names(review)
    all_keys = set().union(*by_edition.values())
    return {"schema": "grossesondes.music.historical-review-novelty.v1",
            "editions": [{"startDate": start, "endDate": end, **counts(keys)}
                         for (start, end), keys in sorted(by_edition.items())],
            "global": counts(all_keys), "memoryNames": len(known),
            "identityAuthenticated": False, "publicationAllowed": False,
            "approvalsProposed": 0}


def read(path):
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Input too large")
    return json.loads(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", required=True, type=Path)
    parser.add_argument("--memory", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = compare(read(args.review), read(args.memory))
    except (OSError, ValueError, UnicodeError, RecursionError):
        raise SystemExit("Historical novelty comparison held; no names or writes")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
