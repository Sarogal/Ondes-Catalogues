"""Temporary research input for independently announced producer bills.

The real intake registry is never edited. These nominations only reach the
existing name/venue research workers. No source authorization, verified
performer claim, genre evidence, stable admission observation or approval is
created. This module has no network access.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

import organizer_feedback_cycle as cycle
import promoter_agenda_probe as probe
import promoter_agendas as promoter

MAX_AGE = 14
MAX_NAMES = 12
PLACEHOLDERS = frozenset({
    "tba", "guest", "guests", "special guest", "special guests", "support",
    "support act", "opening act", "premiere partie", "a confirmer",
    "artiste inconnu", "concert", "festival",
})


def bill_hints(title):
    """Only explicit plus-separated names, never a singleton event title."""
    if not isinstance(title, str) or not 1 <= len(title) <= 350:
        return None
    if (promoter.SENSITIVE.search(title)
            or re.search(r"\b(?:feat\.?|ft\.|featuring|special guests?)\b", title, re.I)):
        return None
    labels = title.split(" + ")
    if not 2 <= len(labels) <= MAX_NAMES:
        return None
    keys = [promoter.key(label) for label in labels]
    if (len(set(keys)) != len(keys)
            or any(not 2 <= len(label.strip()) <= 160 for label in labels)
            or any(len(key) < 2 or key in PLACEHOLDERS for key in keys)
            or any("+" in label or "[" in label or "]" in label
                   or re.search(r"\s[/&]\s", label) for label in labels)):
        return None
    return [label.strip() for label in labels]


def nominations(state, today):
    cycle.validate(state, today)
    item = state["sources"].get("producer", {})
    if item.get("status") != "read" or item.get("attemptedOn") != today.isoformat():
        return []
    snapshot = item.get("snapshot") or {}
    if snapshot.get("asOf") != today.isoformat():
        return []
    history = snapshot.get("detailHistory", {})
    signatures = snapshot.get("indexSignatures", {})
    if (not isinstance(history, dict) or not isinstance(signatures, dict)
            or len(history) > 300 or len(signatures) > 300):
        raise ValueError("Invalid producer research history")
    rows = []
    seen = set()
    for row in snapshot["rows"]:
        url = row.get("sourceUrl")
        if not isinstance(url, str) or promoter.detail_url(url) != url or url in seen:
            raise ValueError("Invalid active producer card")
        seen.add(url)
        signature = probe.index_signature(row)
        entry = history.get(url, {})
        if (signatures.get(url) != signature
                or entry.get("indexSignature") != signature
                or entry.get("lastAttemptStatus") != "read"
                or row.get("sensitiveNotice") is not False
                or row.get("publicationAllowed") is not False
                or row.get("exactCatalogueTitleHints")):
            continue
        detail = entry.get("lastRead", {})
        try:
            last = dt.date.fromisoformat(entry["lastReadOn"])
            date = dt.date.fromisoformat(row["date"])
        except (KeyError, TypeError, ValueError):
            continue
        if (date < today or not 0 <= (today-last).days <= MAX_AGE
                or entry.get("lastAttemptOn") != entry.get("lastReadOn")
                or detail.get("sourceUrl") != url or detail.get("date") != row["date"]
                or detail.get("issues") != []
                or detail.get("publicationAllowed") is not False
                or detail.get("genreToConfirm") is not True
                or promoter.key(detail.get("cityHint")) != promoter.key(row["cityHint"])
                or promoter.venue_key(detail.get("venueHint")) != promoter.venue_key(row["venueHint"])):
            continue
        names = bill_hints(row["title"])
        other = bill_hints(detail.get("title"))
        if not names or not other or list(map(promoter.key, names)) != list(map(promoter.key, other)):
            continue
        # A city discrepancy is not resolved by the producer repeating it.
        # Still research the names, but do not seed a wrong physical venue.
        place_conflict = bool(row.get("cityConflictHints") or any(
            x.get("cityDiffers") for x in row.get("privateReviewHints", [])))
        cid = "producer-research:" + hashlib.sha256(
            (url+"|"+row["date"]).encode("utf-8")).hexdigest()[:24]
        candidate = {
            "candidateId": cid, "source": "producer_visible_bill_research",
            "sourceHint": url, "date": row["date"], "name": row["title"],
            "leadArtist": " + ".join(names),
            "detailReadOn": last.isoformat(), "indexObservedOn": today.isoformat(),
            "reviewBucket": "producer_research_only", "researchOnly": True,
            "sourceAuthorityVerified": False, "officialDetailFound": False,
            "genreToConfirm": True, "lineupToConfirm": True,
            "publicationAllowed": False, "reviewRequired": True,
        }
        if not place_conflict:
            candidate.update(venue=row["venueHint"], city=row["cityHint"],
                             venueAddressToVerify=True, coordinatesToVerify=True)
        rows.append(candidate)
    return rows


def overlay(registry, state, today):
    if (registry.get("schema") != "grossesondes.concert.intake.v1"
            or not isinstance(registry.get("items"), dict)):
        raise ValueError("Invalid real intake registry")
    result = dict(registry, items=dict(registry["items"]))
    for candidate in nominations(state, today):
        cid = candidate["candidateId"]
        if cid in result["items"]:
            raise ValueError("Research key collides with real intake")
        # No observation counters, no officialArtistNames, no sourceUrl.
        result["items"][cid] = {"candidateId": cid, "status": "pending_review",
                                 "researchOnly": True, "candidate": candidate}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve() in (args.registry.resolve(), args.state.resolve()):
        raise ValueError("Output must be a separate temporary file")
    registry = json.loads(args.registry.read_text(encoding="utf-8"))
    state = cycle.load_state(args.state)
    today = dt.datetime.now(ZoneInfo("Europe/Paris")).date()
    result = overlay(registry, state, today)
    # Exclusive creation: never overwrite the real register or another run.
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False)
        file.write("\n")
    print("Temporary research overlay ready; no intake or approval change.")


if __name__ == "__main__":
    main()
