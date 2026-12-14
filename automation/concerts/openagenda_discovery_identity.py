"""Private OpenAgenda discovery alias identity, never publication evidence.

A syndicated URL and the original agenda URL can identify the same export.
Only collapse equivalent observations sharing both numeric UIDs, the exact
date and matching named bill and place. Never erase historical registry rows
or treat an ID from the index as proof of the concert.
"""
from __future__ import annotations

import datetime as dt
import re
from automation.concerts import openagenda_official_concert as oa


def alias_key(candidate):
    if (not isinstance(candidate,dict)
            or candidate.get("source")!="agenda_officiel_openagenda"
            or not oa.is_openagenda_event_url(candidate.get("sourceUrl"))):
        return None
    ids=[]
    for field in ("openAgendaUid","openAgendaEventUid"):
        value=candidate.get(field)
        if not isinstance(value,str) or not re.fullmatch(r"[1-9][0-9]{0,11}",value):
            return None
        ids.append(value)
    date=candidate.get("date")
    try:
        if dt.date.fromisoformat(date).isoformat()!=date:
            return None
    except (ValueError,TypeError):
        return None
    # Compare complete labels rather than an inferred fuzzy artist or
    # venue match. Preserve disagreements for independent source review.
    labels=[]
    for field in ("name","leadArtist","venue","city"):
        value=candidate.get(field)
        if not isinstance(value,str) or not value.strip():
            return None
        labels.append(" ".join(value.casefold().split()))
    return (*ids,date,*labels)


def unique_review_rows(rows, candidate_index):
    """Preserve already-ranked priority, suppress exact aliases in this queue."""
    seen=set()
    result=[]
    for row in rows:
        key=alias_key(row[candidate_index])
        if key is not None:
            if key in seen:
                continue
            seen.add(key)
        result.append(row)
    return result
