"""Per-origin cadence reservation contract, with a local transactional reference.

No network, no robots authorization, no production activation. A caller must
independently authorize its request, honor the returned deadline as a HARD
transport stop (including redirects/retries), and never fetch on store error.
Local SQLite is NOT a shared store across GitHub-hosted runners.
"""
from __future__ import annotations

import json
import re
import secrets
import sqlite3
from dataclasses import dataclass
from time import time_ns

from ondes_robots_policy import origin, excluded_source, MAX_INTERVAL_SECONDS

MAX_LEASE_MS = 120_000
MAX_INTERVAL_MS = MAX_INTERVAL_SECONDS * 1000
MAX_TIME_MS = 253402300799000
TOKEN = re.compile(r"[a-f0-9]{32}\Z")


def utc_ms():
    return time_ns() // 1_000_000


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("Invalid cadence integer")
    return value


def origin_key(url):
    o = origin(url)
    if (o is None or excluded_source(url) or not 1 <= o[2] <= 65535
            or not 1 <= len(o[1]) <= 253):
        raise ValueError("Invalid or excluded coordination origin")
    return json.dumps(o, ensure_ascii=True, separators=(",", ":"))


@dataclass(frozen=True)
class Reservation:
    key: str
    token: str
    deadline_ms: int


@dataclass(frozen=True)
class Decision:
    reason: str
    retry_at_ms: int | None = None
    reservation: Reservation | None = None


def validate(state):
    if state is None:
        return
    if not isinstance(state, dict) or set(state) != {
            "token", "at_ms", "deadline_ms", "interval_ms"}:
        raise ValueError("Invalid cadence state")
    at = integer(state["at_ms"], 1, MAX_TIME_MS)
    integer(state["interval_ms"], 0, MAX_INTERVAL_MS)
    if state["token"] is None:
        if state["deadline_ms"] is not None:
            raise ValueError("Invalid completed cadence state")
    elif (not isinstance(state["token"], str) or not TOKEN.fullmatch(state["token"])
          or type(state["deadline_ms"]) is not int
          or not at < state["deadline_ms"] <= min(at + MAX_LEASE_MS, MAX_TIME_MS)):
        raise ValueError("Invalid active cadence state")


def propose_reservation(state, *, key, now, token, interval_ms, lease_ms):
    """Pure transition; None means no mutation and no permission to fetch."""
    validate(state)
    integer(now, 1, MAX_TIME_MS - MAX_LEASE_MS - MAX_INTERVAL_MS)
    integer(interval_ms, 0, MAX_INTERVAL_MS)
    integer(lease_ms, 1, MAX_LEASE_MS)
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        raise ValueError("Invalid lease token")
    if state is not None:
        if now < state["at_ms"]:
            return None, Decision("clock_skew", state["at_ms"])
        if state["token"] is not None:
            if now < state["deadline_ms"]:
                return None, Decision("origin_busy", state["deadline_ms"])
            # Expiration alone proves neither process death nor socket closure.
            # A confirmed completion (or future authenticated recovery) is
            # required before another worker can acquire this origin.
            return None, Decision("expired_stop_unconfirmed")
        else:
            completed = state["at_ms"]
        due = completed + max(interval_ms, state["interval_ms"])
        if now < due:
            return None, Decision("cadence_deferred", due)
    deadline = now + lease_ms
    updated = {"token": token, "at_ms": now, "deadline_ms": deadline,
               "interval_ms": interval_ms}
    return updated, Decision("reserved", reservation=Reservation(key, token, deadline))


def propose_completion(state, *, now, lease, observed_interval_ms=0):
    """Only the current token can release its own origin; no stale overwrite."""
    validate(state)
    integer(now, 1, MAX_TIME_MS)
    integer(observed_interval_ms, 0, MAX_INTERVAL_MS)
    if (state is None or state["token"] != lease.token
            or state["deadline_ms"] != lease.deadline_ms
            or now < state["at_ms"]):
        return None, False
    return {"token": None, "at_ms": now, "deadline_ms": None,
            "interval_ms": max(state["interval_ms"], observed_interval_ms)}, True


class Coordinator:
    """Store contract: transact(key, transition) is an atomic per-key mutation.

    The store supplies authoritative time inside the transaction. Exceptions
    (including an unknown commit outcome) must not be interpreted as grants.
    The local reference uses the machine UTC clock; a distributed backend
    must use one trusted clock and enforce the same atomic semantics.
    """
    def __init__(self, store):
        self.store = store

    def reserve(self, url, *, interval_seconds, lease_ms):
        key = origin_key(url)
        interval_ms = integer(interval_seconds, 0, MAX_INTERVAL_SECONDS) * 1000
        integer(lease_ms, 1, MAX_LEASE_MS)
        token = secrets.token_hex(16)
        return self.store.transact(key, lambda state, now: propose_reservation(
            state, key=key, now=now, token=token,
            interval_ms=interval_ms, lease_ms=lease_ms))

    def observe(self, url):
        """Read-only diagnostic; never exposes a token or grants a request.

        An expired reservation needs authenticated stop evidence. This view
        is a snapshot, not a basis for a subsequent unreserved download.
        """
        key = origin_key(url)

        def inspect(state, now):
            validate(state)
            integer(now, 1, MAX_TIME_MS)
            if state is None:
                return None, {"status": "empty", "remainingMs": 0}
            if now < state["at_ms"]:
                return None, {"status": "clock_skew", "remainingMs": None}
            if state["token"] is not None:
                remaining = state["deadline_ms"] - now
                if remaining > 0:
                    return None, {"status": "origin_busy", "remainingMs": remaining}
                return None, {"status": "expired_stop_unconfirmed",
                              "remainingMs": None}
            remaining = max(0, state["at_ms"] + state["interval_ms"] - now)
            return None, {"status": "cadence_deferred" if remaining else "idle",
                          "remainingMs": remaining}

        return self.store.transact(key, inspect)

    def complete(self, lease, *, observed_interval_seconds=0):
        if not isinstance(lease, Reservation):
            raise ValueError("Missing reservation")
        interval_ms = integer(observed_interval_seconds, 0, MAX_INTERVAL_SECONDS) * 1000
        return self.store.transact(lease.key, lambda state, now: propose_completion(
            state, now=now, lease=lease, observed_interval_ms=interval_ms))


class LocalSQLiteStore:
    """Offline reference: independent connections, one durable local file.

    A transaction is held only during a state change, never while a fetch
    occurs. The short database write lock does not serialize network activity.
    """
    def __init__(self, path, *, clock=utc_ms):
        self.path = str(path)
        if self.path == ":memory:" or not self.path:
            raise ValueError("A durable local file is required")
        self.clock = clock
        conn = sqlite3.connect(self.path, timeout=5)
        try:
            with conn:
                conn.execute("CREATE TABLE IF NOT EXISTS cadence ("
                             "origin TEXT PRIMARY KEY, state TEXT NOT NULL)")
        finally:
            conn.close()

    def transact(self, key, transition):
        conn = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT state FROM cadence WHERE origin = ?", (key,)).fetchone()
            state = json.loads(row[0]) if row else None
            if row and state is None:
                raise ValueError("Invalid persisted cadence state")
            validate(state)
            updated, result = transition(state, self.clock())
            if updated is not None:
                validate(updated)
                conn.execute("INSERT INTO cadence(origin, state) VALUES (?, ?) "
                             "ON CONFLICT(origin) DO UPDATE SET state = excluded.state",
                             (key, json.dumps(updated, separators=(",", ":"))))
            conn.execute("COMMIT")
            return result
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
