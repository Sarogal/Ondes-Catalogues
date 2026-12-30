"""Private transport telemetry. Never supplies a URL, permission or fetch policy.

A dispatch is an urllib HTTP(S) request preparation after cadence checks, not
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

    def http_request(self, request):
        self.row["dispatches"] += 1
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
