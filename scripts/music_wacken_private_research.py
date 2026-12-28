"""Private, bounded Wacken discovery memory; not an admission registry.

A caller supplies rendered HTML. The transition records its parsed observations
and document hash, not the document or source authentication. No I/O, network,
edition certification, editorial admission or event authority.
"""
import copy
import re
from datetime import date

from automation.concerts.festival_music_encyclopedia import name_key
from scripts import music_wacken_lineup_preview as reader
from scripts import music_wacken_ticket_preview as ticket

SCHEMA = "grossesondes.music.wacken-private-research.v1"
MAX_SNAPSHOTS = 64
HASH = re.compile(r"[0-9a-f]{64}")
FIELDS = {
    "schema", "source", "slug", "declaredEdition", "editionVerified",
    "observedOn", "documentSha256", "labelsVerifiedAgainstDocument",
    "sourceAuthenticated", "coverage", "performanceVerified",
    "publicationAllowed", "approvalsProposed", "rows",
}
ROW_FIELDS = {"sourceArtistSlug", "label", "nameKey", "requiresIdentityReview"}


def empty():
    return {"schema": SCHEMA, "snapshots": {}, "publicationAllowed": False}


def require(condition):
    if not condition:
        raise ValueError("Invalid Wacken private research memory")


def snapshot_key(report):
    return report["observedOn"] + ":" + report["documentSha256"]


def validate(state, *, today):
    require(type(today) is date and isinstance(state, dict)
            and set(state) == set(empty()) and state["schema"] == SCHEMA
            and state["publicationAllowed"] is False
            and isinstance(state["snapshots"], dict)
            and len(state["snapshots"]) <= MAX_SNAPSHOTS)
    for key, report in state["snapshots"].items():
        require(isinstance(report, dict) and set(report) == FIELDS
                and ((report["schema"] == "grossesondes.music.wacken-lineup-preview.v1"
                      and report["source"] == reader.SOURCE)
                     or (report["schema"] == ticket.SCHEMA and report["source"] == ticket.SOURCE
                         and report["declaredEdition"] == ticket.EDITION))
                and report["slug"] == "wacken-open-air"
                and type(report["declaredEdition"]) is int
                and 1990 <= report["declaredEdition"] <= today.year + 2
                and isinstance(report["observedOn"], str)
                and isinstance(report["documentSha256"], str)
                and HASH.fullmatch(report["documentSha256"])
                and report["labelsVerifiedAgainstDocument"] is True
                and report["coverage"] == "unknown"
                and type(report["approvalsProposed"]) is int
                and report["approvalsProposed"] == 0
                and all(report[flag] is False for flag in (
                    "editionVerified", "sourceAuthenticated",
                    "performanceVerified", "publicationAllowed"))
                and isinstance(report["rows"], list)
                and 0 < len(report["rows"]) <= reader.MAX_ROWS)
        day = date.fromisoformat(report["observedOn"])
        require(day.isoformat() == report["observedOn"] and day <= today
                and key == snapshot_key(report))
        if report["schema"] == ticket.SCHEMA:
            seen = set()
            headliners = 0
            for row in report["rows"]:
                require(isinstance(row, dict) and set(row) == ticket.ROW_FIELDS
                        and row["observedIn"] in ("band_text", "headliner_alt")
                        and isinstance(row["label"], str)
                        and row == ticket.label_row(row["label"], row["observedIn"])
                        and row["nameKey"] not in seen)
                seen.add(row["nameKey"])
                headliners += row["observedIn"] == "headliner_alt"
            require(headliners == sum(ticket.GRIDS.values()) and len(seen) > headliners)
        else:
            seen = set()
            for row in report["rows"]:
                require(isinstance(row, dict) and set(row) == ROW_FIELDS
                        and isinstance(row["sourceArtistSlug"], str)
                        and reader.CARD.fullmatch("#/bandfilter/" + row["sourceArtistSlug"] + "#artistdetail")
                        and isinstance(row["label"], str)
                        and row["label"] == row["label"].strip()
                        and bool(name_key(row["label"]))
                        and row["nameKey"] == name_key(row["label"])
                        and row["requiresIdentityReview"] is True
                        and row["sourceArtistSlug"] not in seen)
                seen.add(row["sourceArtistSlug"])


def observe(prior, *, source, edition, observed_on, today, document):
    """Return new private state; exact replays are idempotent.

    A changed roster keeps earlier observations. A conflicting declaration for
    the same date and bytes is rejected. At capacity refuse rather than evict.
    """
    validate(prior, today=today)
    report = (ticket.preview(source, edition, observed_on, today, document)
              if source == ticket.SOURCE else
              reader.preview_lineup(source, edition, observed_on, today, document))
    key = snapshot_key(report)
    old = prior["snapshots"].get(key)
    if old is not None:
        require(old == report)
        return copy.deepcopy(prior)
    require(len(prior["snapshots"]) < MAX_SNAPSHOTS)
    result = copy.deepcopy(prior)
    result["snapshots"][key] = report
    validate(result, today=today)
    return result
