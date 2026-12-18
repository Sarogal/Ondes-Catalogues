"""One-request count-only diagnostic of the pinned annual Motocultor lists.

Unlike 2023–2025, older editions are annual lists, not date-prefixed daily
lists. Never treat secondary lists or cancellation notes as nominations.
No names, dates inferred from years, artist export, registry write or
publication. 2020 and the separate 2021 event are deliberately out of scope.
"""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
from urllib.request import Request, build_opener

from automation.concerts.festival_music_encyclopedia import name_key
from scripts import music_motocultor_archive_probe as pinned

YEARS = tuple(range(2010, 2020)) + (2022,)


class AnnualLists(pinned.EditionLists):
    """Reuse the guarded markup reader, selecting ONLY annual headings."""
    def __init__(self):
        super().__init__()
        self.rows = {year: [] for year in YEARS}
        self.paragraphs = {year: [] for year in YEARS}

    def handle_endtag(self, tag):
        if not self.skip and self.heading is not None and tag == self.heading[0]:
            match = re.fullmatch(r"édition\s+(\d{4})", pinned.compact(self.heading[1]), re.I)
            if tag == "h3" and match and int(match.group(1)) in YEARS:
                year = int(match.group(1))
                if year in self.seen or self.heading[2]:
                    raise ValueError("Duplicate or hidden selected annual edition")
                self.seen.add(year)
                self.year = year
            self.heading = None
            return
        super().handle_endtag(tag)


def diagnostic(body, today):
    if type(today) is not dt.date or today.year <= max(YEARS):
        raise ValueError("Selected annual inventory is not historical")
    raw = pinned.response_snapshot(body)
    parser = AnnualLists()
    parser.feed(raw.decode("utf-8"))
    parser.close()
    if (parser.seen != set(YEARS) or parser.heading is not None
            or parser.li is not None or parser.p is not None or parser.skip):
        raise ValueError("Incomplete annual edition inventory")
    counts, all_keys = [], set()
    for year in YEARS:
        rows, notes = parser.rows[year], parser.paragraphs[year]
        if not 1 <= len(rows) <= 20 or len(notes) > 20:
            raise ValueError("Unexpected annual list or note count")
        first, unsafe = rows[0]
        primary_cancellation = bool(pinned.CANCELLATION.search(first))
        keys = set()
        number = ambiguous = 0
        # A struck-out or hidden primary list must not be tokenized. Other
        # editions can still be counted; all subsequent rows are notes only.
        if not unsafe and not primary_cancellation:
            labels = re.split(r",\s+", first)
            if not 2 <= len(labels) <= 200:
                raise ValueError("Unexpected annual primary list length")
            for label in labels:
                key = name_key(label)
                if not key:
                    raise ValueError("Invalid annual source token")
                keys.add(key)
                ambiguous += int("(" in label or ")" in label
                                 or label.endswith(".") or key.startswith("et "))
            number = len(labels)
            all_keys.update(keys)
        secondary_cancel = sum(bool(pinned.CANCELLATION.search(row)) for row, _ in rows[1:])
        notes_cancel = sum(bool(pinned.CANCELLATION.search(note)) for note in notes)
        counts.append({
            "year": year, "listItems": len(rows), "paragraphs": len(notes),
            "primaryListHeld": bool(unsafe or primary_cancellation),
            "primaryTokenCount": number, "primaryDistinctTokens": len(keys),
            "possibleEditorialHolds": ambiguous,
            "unsafeListItems": sum(held for _, held in rows),
            "secondaryCancellationLists": secondary_cancel,
            "cancellationParagraphs": notes_cancel,
            "requiresCancellationReview": bool(primary_cancellation or unsafe or secondary_cancel
                                               or notes_cancel or len(rows) > 1),
        })
    return {
        "schema": "grossesondes.music.motocultor-annual-archive-probe.v1",
        "source": pinned.SOURCE, "htmlSha256": hashlib.sha256(raw).hexdigest(),
        "editions": counts, "distinctPrimaryTokensAcrossEditions": len(all_keys),
        "excludedYears": [2020, 2021], "editionDatesVerified": False,
        "requiresEditorialReview": True, "performanceVerified": False,
        "publicationAllowed": False, "approvalsProposed": 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--response", type=Path)
    source.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        if args.fetch:
            req = Request(pinned.request_url(), headers={"User-Agent": pinned.USER_AGENT,
                                                        "Accept": "application/json"})
            with build_opener(pinned.NoRedirect()).open(req, timeout=20) as response:
                if response.headers.get_content_type() != "application/json":
                    raise ValueError("Unexpected API content type")
                body = response.read(pinned.MAX_BYTES + 1)
        else:
            with args.response.open("rb") as stream:
                body = stream.read(pinned.MAX_BYTES + 1)
        print(json.dumps(diagnostic(body, dt.date.today()), sort_keys=True))
    except (OSError, ValueError, UnicodeError, RecursionError, KeyError):
        raise SystemExit("Annual Motocultor diagnostic held; no retry, artist export or import")


if __name__ == "__main__":
    main()
