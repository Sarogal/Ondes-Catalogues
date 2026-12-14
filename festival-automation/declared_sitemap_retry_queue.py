"""Private, serial Festival sitemap retry selection; not a Publisher input.

The caller supplies independently signed eligible sites and the ordinary
rotation for this cycle. Checkpoints never nominate new sites. A selection
only allocates existing sitemap slots, not a network or publication grant.
No production caller, file storage, remote write or distributed clock here.
"""
from __future__ import annotations

from time import time

from official_programme_sitemap import (
    DeclaredSitemapRetry, RETRY_TTL_SECONDS, SITEMAP_AGENT, sitemap_url,
)

SCHEMA = "ondes.festival.sitemap-retry-queue.v1"
MAX_ORIGINS = 64
MAX_SLOTS = 2


class SitemapRetryQueue:
    def __init__(self, previous, eligible_sites, *, clock=time):
        self.clock = clock
        self.sites = {}
        self.pending = {}
        self.invalidated = 0
        self.overflow = 0
        for site in eligible_sites:
            key = sitemap_url(site)
            if key is not None:
                self.sites.setdefault(key, site)
        if previous is None:
            return
        if (not isinstance(previous, dict)
                or previous.get("schema") != SCHEMA
                or previous.get("publicationAllowed") is not False
                or not isinstance(previous.get("records"), list)
                or len(previous["records"]) > MAX_ORIGINS):
            self.invalidated += 1
            return
        seen = set()
        duplicates = set()
        for row in previous["records"]:
            key = row.get("origin") if isinstance(row, dict) else None
            if not isinstance(key, str) or key not in self.sites:
                self.invalidated += 1
                continue
            if key in seen:
                self.invalidated += 1
                if key not in duplicates and key in self.pending:
                    self.pending.pop(key)
                    self.invalidated += 1
                duplicates.add(key)
                continue
            seen.add(key)
            retry = DeclaredSitemapRetry(row, wall_clock=clock)
            if self.timing(key, retry) is None:
                self.invalidated += 1
                continue
            self.pending[key] = retry

    def timing(self, key, retry):
        valid = retry.validate(self.sites[key])
        if valid is None:
            return None
        _, selected, policy, fetched = valid
        interval = policy.verdict(SITEMAP_AGENT, selected, pacing=True)[
            "minimum_interval_seconds"]
        due = fetched + interval
        expires = fetched + RETRY_TTL_SECONDS
        # A checkpoint with no usable window cannot be considered a due retry.
        # Its origin remains eligible for ordinary rotation.
        return (due, expires) if due < expires else None

    def prune(self):
        for key, retry in list(self.pending.items()):
            if self.timing(key, retry) is None:
                self.pending.pop(key)
                self.invalidated += 1

    def plan(self, ordinary_sites, *, limit=MAX_SLOTS, tick=0):
        """Return (site, is_retry) pairs using only the existing slot budget.

        Preserve one ordinary slot when both lanes have work and limit=2.
        With a single slot, alternate due retries and ordinary work by tick.
        A premature retry consumes no slot. Caller still checks live eligibility
        and must not run a conflicting transport while a retry is pending.
        """
        if (type(limit) is not int or not 0 <= limit <= MAX_SLOTS
                or type(tick) is not int or tick < 0):
            raise ValueError("Invalid sitemap selection budget")
        self.prune()
        now = self.clock()
        due = []
        for key, retry in self.pending.items():
            timing = self.timing(key, retry)
            if timing is not None and timing[0] <= now:
                due.append((timing[0], key))
        due.sort()
        ordinary = []
        seen = set()
        for site in ordinary_sites:
            key = sitemap_url(site)
            if (key in self.sites and key not in self.pending and key not in seen):
                seen.add(key)
                ordinary.append((self.sites[key], False))
        if due and ordinary:
            retry_slots = (1 if tick % 2 == 0 else 0) if limit == 1 else max(0, limit - 1)
        else:
            retry_slots = limit
        selected = [(self.sites[key], True) for _, key in due[:retry_slots]]
        return (selected + ordinary)[:limit]

    def checkpoint(self, site):
        key = sitemap_url(site)
        if key not in self.sites:
            raise ValueError("Site not independently eligible")
        prior = self.pending.get(key)
        return DeclaredSitemapRetry(
            prior.export(self.sites[key]) if prior else None, wall_clock=self.clock)

    def update(self, site, retry):
        key = sitemap_url(site)
        if key not in self.sites or not isinstance(retry, DeclaredSitemapRetry):
            raise ValueError("Invalid sitemap retry update")
        record = retry.export(self.sites[key])
        candidate = DeclaredSitemapRetry(record, wall_clock=self.clock)
        if record is None or self.timing(key, candidate) is None:
            self.pending.pop(key, None)
            return
        self.prune()
        if key not in self.pending and len(self.pending) >= MAX_ORIGINS:
            self.overflow += 1
            return
        self.pending[key] = candidate

    def export_private(self):
        self.prune()
        records = []
        for key in sorted(self.pending):
            record = self.pending[key].export(self.sites[key])
            if record is not None:
                records.append(record)
        return {"schema": SCHEMA, "publicationAllowed": False, "records": records}

    def summary(self):
        self.prune()
        now = self.clock()
        due = sum(timing is not None and timing[0] <= now
                  for timing in (self.timing(key, retry)
                                 for key, retry in self.pending.items()))
        return {"pending": len(self.pending), "due": due,
                "waiting": len(self.pending) - due,
                "invalidated": self.invalidated, "overflow": self.overflow}
