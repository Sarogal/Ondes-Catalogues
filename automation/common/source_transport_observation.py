"""Private transport telemetry. Never supplies a URL, permission or fetch policy.

A dispatch is an urllib HTTP(S) request preparation after cadence checks, or
a call to the existing DNS-pinned HTTPS reader after URL checks. It is not
a successful response, a TCP packet, or a verified editorial result.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic_ns
from urllib.request import BaseHandler

SCHEMA = "grossesondes.source-transport.v1"
KINDS = ("root", "robots", "auxiliary", "feed", "rss_detail")
FIELDS = ("logicalCalls", "dispatches", "failedCalls", "elapsedMs")
MAX_COUNT = 100_000_000
_ACTIVE = ContextVar("source_transport_observation", default=None)


def new_cost():
    return {"schema": SCHEMA, "kinds": {
        kind: {field: 0 for field in FIELDS} for kind in KINDS
    }}


@contextmanager
def observe(cost, kind):
    """Bind the caller's registered-source cost bucket for one existing read."""
    token = _ACTIVE.set((cost, kind) if cost is not None and kind in KINDS else None)
    try:
        yield
    finally:
        _ACTIVE.reset(token)


class DispatchCounter(BaseHandler):
    # The existing cadence handler runs at 400. Do not record a dispatch
    # when its required wait cannot complete; count permitted redirects too.
    handler_order = 490

    def __init__(self, row):
        self.row = row

    def dispatch(self):
        """Record one permitted request dispatch, including the pinned reader."""
        self.row["dispatches"] += 1

    def http_request(self, request):
        self.dispatch()
        return request

    https_request = http_request


@contextmanager
def measure_download():
    active = _ACTIVE.get()
    if active is None:
        yield None
        return
    cost, kind = active
    row = cost["kinds"][kind]
    started = monotonic_ns()
    row["logicalCalls"] += 1
    try:
        yield DispatchCounter(row)
    except BaseException:
        row["failedCalls"] += 1
        raise
    finally:
        row["elapsedMs"] += max(0, monotonic_ns() - started) // 1_000_000


def validate_cost(cost):
    """Copy only bounded closed-schema counters; omit malformed telemetry."""
    if not isinstance(cost, dict) or cost.get("schema") != SCHEMA:
        return None
    kinds = cost.get("kinds")
    if not isinstance(kinds, dict) or set(kinds) != set(KINDS):
        return None
    result = new_cost()
    for kind in KINDS:
        row = kinds[kind]
        if not isinstance(row, dict) or set(row) != set(FIELDS):
            return None
        if any(type(row[k]) is not int or not 0 <= row[k] <= MAX_COUNT for k in FIELDS):
            return None
        if row["failedCalls"] > row["logicalCalls"]:
            return None
        if not row["logicalCalls"] and any(row.values()):
            return None
        result["kinds"][kind] = dict(row)
    if any(sum(row[k] for row in result["kinds"].values()) > MAX_COUNT for k in FIELDS):
        return None
    return result


def totals(cost):
    clean = validate_cost(cost)
    if clean is None:
        return None
    return {k: sum(row[k] for row in clean["kinds"].values()) for k in FIELDS}


def regional_transport_fields(row, day, page_kind):
    """Sanitize a private root/page diagnostic's optional transport envelope."""
    from datetime import date, datetime, timezone
    from zoneinfo import ZoneInfo

    if not isinstance(row, dict) or page_kind not in ("ROOT", "PAGINATION"):
        return {}
    method = row.get("transportMethod")
    cost = validate_cost(row.get("transportObservation"))
    if method not in ("urllib", "dns_pinned") or cost is None:
        return {}
    try:
        captured = datetime.fromisoformat(row.get("transportObservedAt"))
        if captured.tzinfo is None or captured.astimezone(
                ZoneInfo("Europe/Paris")).date() != date.fromisoformat(day):
            return {}
    except (ValueError, TypeError, OverflowError):
        return {}
    expected = "root" if page_kind == "ROOT" else "auxiliary"
    if any(any(values.values()) for kind, values in cost["kinds"].items()
           if kind != expected):
        return {}
    if cost["kinds"][expected]["logicalCalls"] > 1:
        return {}
    return {"transportObservation": cost,
            "transportObservedAt": captured.astimezone(timezone.utc).isoformat(),
            "transportMethod": method}
