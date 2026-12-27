"""Private OpenAgenda discovery routing and alias identity, never publication evidence.

A syndicated URL and the original agenda URL can identify the same export.
Only collapse equivalent observations sharing both numeric UIDs, the exact
date and matching named bill and place. Never erase historical registry rows
or treat an ID from the index as proof of the concert.
"""
from __future__ import annotations

import datetime as dt
import re
from automation.concerts import openagenda_official_concert as oa


def registered_mirror_candidate(candidate):
    """Project a registered venue's mirror into the existing UID proof lane.

    No private observation is modified and no approval is granted. The
    pinned agenda ID is confirmed by the official UID export, including
    origin slug, event slug, date, place and entire visible roster.
    """
    if not isinstance(candidate, dict) or candidate.get("source") != "nautilus_openagenda_index_review":
        return candidate
    from automation.concerts import nautilus_openagenda_review as mirror
    detail = candidate.get("eventDetailUrl")
    if (not isinstance(detail, str) or candidate.get("sourcePage") != mirror.AGENDA
            or candidate.get("sourceUrl") != detail
            or mirror.detail_url(detail) != detail
            or candidate.get("venue") != mirror.PROFILE["name"]
            or candidate.get("city") != mirror.PROFILE["city"]
            or candidate.get("visibleBillEvidenceScope") !=
                "nautilus_index_artist_annotations_review_only"):
        return None
    names = candidate.get("visibleBillNames")
    if (not isinstance(names, list) or not names
            or not all(isinstance(n, str) and n.strip() for n in names)
            or candidate.get("leadArtist") != " + ".join(names)):
        return None
    event_uid = candidate.get("sourceEventId")
    if not isinstance(event_uid, str) or not re.fullmatch(r"[1-9][0-9]{0,11}", event_uid):
        return None
    agenda_uid = "64371698"
    try:
        oa.official_export_url(agenda_uid, event_uid)
    except (TypeError, ValueError):
        return None
    slug = detail.rsplit("/", 1)[-1]
    url = f"https://openagenda.com/le-nautilus-perpignan/events/{event_uid}_{slug}"
    if not oa.is_openagenda_event_url(url):
        return None
    return {**candidate, "source": "agenda_officiel_openagenda",
            "sourceUrl": url, "eventDetailUrl": url, "sourcePage": url,
            "openAgendaUid": agenda_uid, "openAgendaEventUid": event_uid,
            "mirrorObservedUrl": detail, "mirrorObservedBill": list(names)}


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
