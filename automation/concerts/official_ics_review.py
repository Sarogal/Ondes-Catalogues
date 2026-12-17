"""Official iCalendar evidence inventory, distinct from concert admission.

Stable UID and revision hints support review across changed dates. Missing
entries are never cancellations. No recurrence expansion, genre inference,
automatic deduplication or publication. Raw descriptions and contact fields
are deliberately not retained.
"""
from __future__ import annotations
from collections import Counter
import datetime as dt
import hashlib
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from feeds import unfold_ics, ics_unescape, nonconcert_title, cancelled_title

MAX_BODY = 2_000_000
MAX_EVENTS = 300
FIELDS = {"UID", "SUMMARY", "DTSTART", "DTEND", "URL", "DESCRIPTION", "LOCATION",
          "CATEGORIES", "STATUS", "SEQUENCE", "DTSTAMP", "CREATED", "LAST-MODIFIED",
          "RRULE", "RDATE", "EXDATE", "RECURRENCE-ID"}
LOCAL = "Europe/Paris"
SCHEMA = "grossesondes.concert.official-ics-review.v1"


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def property_line(line):
    if ":" not in line:
        raise ValueError("Malformed content line")
    left, value = line.split(":", 1)
    parts = left.split(";")
    name = parts[0].upper()
    if not re.fullmatch(r"[A-Z0-9-]+", name):
        raise ValueError("Malformed property")
    parameters = {}
    for part in parts[1:]:
        k, sep, v = part.partition("=")
        k = k.upper()
        if not sep or not k or k in parameters:
            raise ValueError("Ambiguous property parameters")
        parameters[k] = v.strip('"')
    return name, parameters, value


def calendar(body):
    if not isinstance(body, str) or not 0 < len(body.encode("utf-8")) <= MAX_BODY:
        raise ValueError("Invalid calendar size")
    lines = [line for line in unfold_ics(body.lstrip("\ufeff")) if line]
    if not lines or lines[0].upper() != "BEGIN:VCALENDAR" or lines[-1].upper() != "END:VCALENDAR":
        raise ValueError("Incomplete calendar")
    stack, meta, events, current = [], {}, [], None
    for index, line in enumerate(lines):
        if index > 0 and not stack:
            raise ValueError("Multiple calendars or trailing content")
        if len(line) > 160_000:
            raise ValueError("Oversized property")
        if line.upper().startswith("BEGIN:"):
            component = line[6:].upper()
            if len(stack) >= 8 or (not stack and component != "VCALENDAR"):
                raise ValueError("Invalid component nesting")
            if component == "VCALENDAR" and stack:
                raise ValueError("Nested calendar")
            if component == "VEVENT":
                if stack != ["VCALENDAR"] or current is not None:
                    raise ValueError("Nested event")
                current = {}
            stack.append(component)
            continue
        if line.upper().startswith("END:"):
            component = line[4:].upper()
            if not stack or stack[-1] != component:
                raise ValueError("Unbalanced components")
            if component == "VEVENT":
                events.append(current)
                current = None
                if len(events) > MAX_EVENTS:
                    raise ValueError("Event limit exceeded")
            stack.pop()
            continue
        if not stack:
            raise ValueError("Property outside calendar")
        if stack not in (["VCALENDAR"], ["VCALENDAR", "VEVENT"]):
            continue  # VALARM, VTIMEZONE and other nested components cannot overwrite event fields
        # Ignore contact fields, even if they contain parameter syntax outside
        # this minimal parser's supported subset.
        field = line.split(":", 1)[0].split(";", 1)[0].upper()
        allowed = {"VERSION", "METHOD", "X-WR-TIMEZONE"} if len(stack) == 1 else FIELDS
        if field not in allowed:
            continue
        name, params, value = property_line(line)
        target = meta if len(stack) == 1 else current
        if name in target:
            # Repeat recurrence/exception properties are already a review hold.
            if name in {"RRULE", "RDATE", "EXDATE", "RECURRENCE-ID"}:
                continue
            raise ValueError("Repeated singleton property")
        target[name] = (params, value)
    if stack or meta.get("VERSION", ({}, ""))[1] != "2.0":
        raise ValueError("iCalendar 2.0 required")
    return meta, events


def value(record, key):
    return record.get(key, ({}, ""))[1]


def clock(prop, calendar_zone, local_zone):
    if not prop:
        return None
    params, raw = prop
    if re.fullmatch(r"\d{8}", raw):
        if params.get("VALUE", "DATE") != "DATE" or "TZID" in params:
            raise ValueError("Conflicting date parameters")
        return {"date": dt.datetime.strptime(raw, "%Y%m%d").date().isoformat(),
                "time": None, "timezone": None, "clockSource": "date_only"}
    if not re.fullmatch(r"\d{8}T\d{6}Z?", raw) or params.get("VALUE", "DATE-TIME") != "DATE-TIME":
        raise ValueError("Invalid date-time")
    naive = dt.datetime.strptime(raw.removesuffix("Z"), "%Y%m%dT%H%M%S")
    if raw.endswith("Z"):
        if "TZID" in params:
            raise ValueError("UTC and TZID conflict")
        aware = naive.replace(tzinfo=dt.timezone.utc)
        kind, zone = "utc", "UTC"
    else:
        zone = params.get("TZID") or calendar_zone
        if not zone:
            # Floating time has no justified absolute offset.
            return {"date": naive.date().isoformat(), "time": naive.time().isoformat(),
                    "timezone": None, "clockSource": "floating_unresolved"}
        tz = ZoneInfo(zone)
        valid = []
        for fold in (0, 1):
            candidate = naive.replace(tzinfo=tz, fold=fold)
            if candidate.astimezone(dt.timezone.utc).astimezone(tz).replace(tzinfo=None) == naive:
                if all(candidate.utcoffset() != x.utcoffset() for x in valid):
                    valid.append(candidate)
        if len(valid) != 1:
            raise ValueError("Ambiguous or nonexistent local time")
        aware = valid[0]
        kind = "tzid" if "TZID" in params else "calendar_declared_floating"
    local = aware.astimezone(ZoneInfo(local_zone))
    return {"date": local.date().isoformat(), "time": local.time().isoformat(),
            "timezone": local_zone, "clockSource": kind, "sourceTimezone": zone,
            "utc": aware.astimezone(dt.timezone.utc).isoformat()}


def same_origin_url(raw, feed_url):
    try:
        if not raw or len(raw) > 600 or any(ord(c) < 33 for c in raw):
            return None
        u, feed = urlsplit(raw), urlsplit(feed_url)
        if (u.scheme == feed.scheme == "https" and u.netloc == feed.netloc
                and u.hostname and not u.username and not u.password and not u.query
                and not u.fragment and u.path not in ("", "/", feed.path)
                and "%" not in u.path and ".." not in u.path.split("/")):
            return u.geturl()
    except ValueError:
        pass
    return None


def stamp(raw):
    if not raw:
        return None
    if not re.fullmatch(r"\d{8}T\d{6}Z?", raw):
        raise ValueError("Invalid revision timestamp")
    parsed = dt.datetime.strptime(raw.removesuffix("Z"), "%Y%m%dT%H%M%S")
    return {"value": parsed.isoformat() + ("Z" if raw.endswith("Z") else ""),
            "utcDeclared": raw.endswith("Z")}


def review(body, feed_url, today, local_zone=LOCAL):
    u = urlsplit(feed_url)
    if u.scheme != "https" or not u.hostname or u.username or u.password or type(today) is not dt.date:
        raise ValueError("Invalid official feed context")
    meta, events = calendar(body)
    calendar_zone = value(meta, "X-WR-TIMEZONE") or None
    if calendar_zone:
        ZoneInfo(calendar_zone)
    method = value(meta, "METHOD").upper() or None
    if method not in (None, "PUBLISH", "CANCEL", "REQUEST"):
        raise ValueError("Unsupported calendar method")
    uid_counts = Counter(value(row, "UID") for row in events)
    held, rows = Counter(), []
    for row in events:
        uid = value(row, "UID")
        if not uid or len(uid) > 500 or uid_counts[uid] != 1:
            held["missing_or_duplicate_uid"] += 1
            continue
        if set(row) & {"RRULE", "RDATE", "EXDATE", "RECURRENCE-ID"}:
            held["recurring_or_exception"] += 1
            continue
        try:
            title = ics_unescape(value(row, "SUMMARY")).strip()
            if not 1 <= len(title) <= 350:
                raise ValueError("Invalid summary")
            start = clock(row.get("DTSTART"), calendar_zone, local_zone)
            end = clock(row.get("DTEND"), calendar_zone, local_zone)
            if start is None:
                raise ValueError("Missing start")
            if end and (bool(start.get("utc")) != bool(end.get("utc"))
                        or (start["time"] is None) != (end["time"] is None)
                        or (start.get("utc") and end.get("utc") and end["utc"] <= start["utc"])
                        or (not start.get("utc") and not end.get("utc")
                            and (end["date"], end["time"] or "") <= (start["date"], start["time"] or ""))):
                raise ValueError("Inconsistent end")
            raw_sequence = value(row, "SEQUENCE")
            sequence = None
            if raw_sequence:
                if not re.fullmatch(r"\d{1,10}", raw_sequence) or int(raw_sequence) > 2147483647:
                    raise ValueError("Invalid sequence")
                sequence = int(raw_sequence)
            modified = stamp(value(row, "LAST-MODIFIED"))
            created = stamp(value(row, "CREATED"))
            dtstamp = stamp(value(row, "DTSTAMP"))
            status = value(row, "STATUS").upper() or None
            if status not in (None, "CONFIRMED", "TENTATIVE", "CANCELLED"):
                raise ValueError("Unsupported event status")
        except (ValueError, ZoneInfoNotFoundError, OverflowError):
            held["invalid_or_ambiguous_event"] += 1
            continue
        if start["date"] < today.isoformat():
            held["past_event"] += 1
            continue
        description = value(row, "DESCRIPTION")
        cancel = method == "CANCEL" or status == "CANCELLED" or cancelled_title(title)
        rows.append({"uidKey": digest(feed_url+"|"+uid), "title": title,
                     "start": start, "end": end,
                     "endExclusiveDate": bool(end and end["time"] is None),
                     "sourceUrl": same_origin_url(value(row, "URL"), feed_url),
                     "descriptionPresent": bool(description),
                     "descriptionSha256": digest(description) if description else None,
                     "categories": [ics_unescape(x).strip() for x in value(row, "CATEGORIES").split(",") if x.strip()][:20],
                     "locationHint": ics_unescape(value(row, "LOCATION"))[:300] or None,
                     "lastModified": modified, "created": created, "dtstamp": dtstamp,
                     "sequence": sequence, "status": status, "cancellationNotice": cancel,
                     "nonconcertTitleHint": nonconcert_title(title),
                     "genreToConfirm": True, "publicationAllowed": False})
    return {"schema": SCHEMA, "source": feed_url, "asOf": today.isoformat(),
            "calendarTimezone": calendar_zone, "method": method,
            "totalEvents": len(events), "held": dict(held), "rows": rows,
            "publicationAllowed": False, "approvalsProposed": 0}


def compare(previous, current):
    """Review change notices; never accept deletions or upgrades automatically."""
    if (previous.get("schema") != SCHEMA or current.get("schema") != SCHEMA
            or previous.get("source") != current.get("source")):
        raise ValueError("Mismatched calendar snapshots")
    before = {r["uidKey"]: r for r in previous["rows"]}
    after = {r["uidKey"]: r for r in current["rows"]}
    if len(before) != len(previous["rows"]) or len(after) != len(current["rows"]):
        raise ValueError("Duplicate UID key")
    notices = []
    for uid in sorted(set(before) | set(after)):
        a, b = before.get(uid), after.get(uid)
        if b is None:
            reason = "MISSING_NOT_CANCELLATION"
        elif a is None:
            reason = "CANCELLATION_REVIEW" if b["cancellationNotice"] else "NEW_REVIEW"
        elif a["sequence"] is not None and b["sequence"] is not None and b["sequence"] < a["sequence"]:
            reason = "SEQUENCE_REGRESSION_HOLD"
        elif b["cancellationNotice"]:
            reason = "CANCELLATION_REVIEW"
        elif any(a[k] != b[k] for k in ("title", "start", "end", "sourceUrl",
                                       "descriptionSha256", "locationHint", "status")):
            reason = "CHANGED_REVIEW"
        else:
            continue
        notices.append({"uidKey": uid, "reason": reason, "publicationAllowed": False})
    return notices
