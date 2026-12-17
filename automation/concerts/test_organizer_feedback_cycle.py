"""Offline guards for one daily private producer/calendar review."""
import datetime as dt
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import organizer_feedback_cycle as c
import promoter_agenda_probe as p
import official_ics_review as ics

DAY = dt.date(2026, 12, 17)
CAT = {"schemaVersion": 1, "artists": [], "venues": [], "events": []}
REG = {"schema": "grossesondes.concert.intake.v1", "items": {}}
EMPTY = {"schema": c.SCHEMA, "publicationAllowed": False, "approvalsProposed": 0, "sources": {}}


def producer(cat, *, today, registry, detail_limit, prior_attempts, prior_signatures):
    assert registry is REG and detail_limit == 4
    return {"schema": "grossesondes.concert.promoter-agenda-review.v1",
            "source": p.promoter.BASE, "asOf": today.isoformat(), "rows": [],
            "publicationAllowed": False, "approvalsProposed": 0,
            "detailAttempts": {}, "indexSignatures": {}, "detailReviews": []}


def calendar(cat, today, empty=False):
    event = "" if empty else ("BEGIN:VEVENT\nUID:example\nSUMMARY:Example\n"
                              "DTSTART:20270123T200000\nEND:VEVENT\n")
    return ics.review("BEGIN:VCALENDAR\nVERSION:2.0\n"+event+"END:VCALENDAR",
                      c.calendar.FEED, today)


class PrivateFeedbackCycleTests(unittest.TestCase):
    def test_once_per_civil_day_and_no_registry_change(self):
        r=c.cycle(EMPTY,CAT,REG,DAY,producer_read=producer,calendar_read=calendar)
        self.assertEqual(set(r["sources"]), {"producer","calendar"})
        self.assertEqual(r["sources"]["producer"]["status"],"read")
        self.assertEqual(r["sources"]["calendar"]["changeNotices"],[])
        self.assertFalse(r["publicationAllowed"])
        self.assertEqual(REG["items"],{})
        self.assertEqual(EMPTY["sources"],{})
        def fail(*a, **k):
            self.fail("same-day source reread")
        self.assertEqual(c.cycle(r,CAT,REG,DAY,producer_read=fail,calendar_read=fail),r)

    def test_failures_preserve_snapshot_without_freshness_or_cancellation(self):
        r=c.cycle(EMPTY,CAT,REG,DAY,producer_read=producer,calendar_read=calendar)
        tomorrow=DAY+dt.timedelta(days=1)
        def fail(*args, **kwargs):
            raise OSError("unavailable")
        n=c.cycle(r,CAT,REG,tomorrow,producer_read=fail,calendar_read=fail)
        for k in c.SOURCES:
            self.assertEqual(n["sources"][k]["status"],"held")
            self.assertEqual(n["sources"][k]["attemptedOn"],tomorrow.isoformat())
            self.assertEqual(n["sources"][k]["snapshot"],r["sources"][k]["snapshot"])
        self.assertEqual(n["sources"]["calendar"]["changeNotices"],[])

    def test_missing_event_is_not_cancellation_and_prior_attempts_forwarded(self):
        r=c.cycle(EMPTY,CAT,REG,DAY,producer_read=producer,calendar_read=calendar)
        tomorrow=DAY+dt.timedelta(days=1)
        def read(cat, **kwargs):
            self.assertEqual(kwargs["prior_attempts"],r["sources"]["producer"]["snapshot"]["detailAttempts"])
            return producer(cat, **kwargs)
        n=c.cycle(r,CAT,REG,tomorrow,producer_read=read,
                  calendar_read=lambda cat, day:calendar(cat,day,empty=True))
        self.assertEqual(n["sources"]["calendar"]["changeNotices"][0]["reason"],
                         "MISSING_NOT_CANCELLATION")
        self.assertFalse(n["sources"]["calendar"]["changeNotices"][0]["publicationAllowed"])

    def test_stale_success_and_forged_source_held(self):
        def stale(cat, **kwargs):
            return dict(producer(cat, **kwargs), asOf="2026-12-16")
        def forged(cat, today):
            return dict(calendar(cat,today), source="https://other.example/")
        r=c.cycle(EMPTY,CAT,REG,DAY,producer_read=stale,calendar_read=forged)
        self.assertTrue(all(v["status"]=="held" and "snapshot" not in v
                            for v in r["sources"].values()))

    def test_rotation_does_not_read_old_or_unlinked_urls(self):
        from test_promoter_agendas import index, card, detail
        base=p.promoter.BASE
        urls=[base+"a/",base+"b/",base+"c/"]
        listing=index(*(card(title="Example + Support",url=u) for u in urls))
        calls=[]
        def fetch(url):
            calls.append(url)
            return (listing if url==base else detail()),url
        r=p.run(CAT,today=DAY,detail_limit=1,
                prior_attempts={urls[0]:DAY.isoformat(),base+"unlinked/":"2026-12-01"},
                fetch=fetch,robots=lambda *_:True,sleep=lambda *_:None)
        self.assertEqual(calls,[base,urls[1]])
        self.assertNotIn(base+"unlinked/",r["detailAttempts"])
        self.assertEqual(r["detailAttempts"][urls[1]],DAY.isoformat())


    def test_accumulated_details_preserve_date_and_invalidate_changed_card(self):
        from test_promoter_agendas import index, card, detail
        base = p.promoter.BASE
        urls = [base+"a/", base+"b/"]
        def read(day, *, changed=False, prior=None, fail=None):
            cards = [card(title="Changed + Support" if changed and i == 0 else "Example + Support",
                          url=u) for i, u in enumerate(urls)]
            listing = index(*cards)
            def fetch(url):
                if url == base:
                    return listing, url
                if url == fail:
                    raise OSError("unavailable")
                return detail(title="Changed + Support" if changed and url == urls[0]
                              else "Example + Support"), url
            snapshot = p.run(CAT, today=day, detail_limit=1,
                             prior_attempts=(prior or {}).get("detailAttempts"),
                             prior_signatures=(prior or {}).get("indexSignatures"),
                             fetch=fetch, robots=lambda *_: True, sleep=lambda *_: None)
            return c.retain_detail_history(prior, snapshot)
        first = read(DAY)
        second = read(DAY+dt.timedelta(days=1), prior=first)
        self.assertEqual(second["detailCoverage"]["readCards"], 2)
        self.assertEqual(second["detailHistory"][urls[0]]["lastReadOn"], DAY.isoformat())
        self.assertEqual(second["detailHistory"][urls[1]]["lastReadOn"], "2026-12-18")
        third = read(DAY+dt.timedelta(days=2), prior=second, changed=True, fail=urls[0])
        self.assertEqual(third["detailCoverage"]["readCards"], 1)
        self.assertEqual(third["detailHistory"][urls[0]]["lastAttemptStatus"], "detail_held")
        self.assertNotIn("lastRead", third["detailHistory"][urls[0]])
        self.assertEqual(third["detailHistory"][urls[1]]["lastReadOn"], "2026-12-18")

    def test_transient_detail_failure_keeps_previous_success_as_history(self):
        from test_promoter_agendas import index, card, detail
        url = p.promoter.BASE+"a/"
        listing = index(card(url=url))
        def run(day, prior, fail):
            def fetch(u):
                if u == p.promoter.BASE:
                    return listing, u
                if fail:
                    raise OSError("temporary")
                return detail(), u
            snapshot = p.run(CAT,today=day,detail_limit=1,
                             prior_attempts=(prior or {}).get("detailAttempts"),
                             prior_signatures=(prior or {}).get("indexSignatures"),
                             fetch=fetch,robots=lambda *_:True,sleep=lambda *_:None)
            return c.retain_detail_history(prior,snapshot)
        first=run(DAY,None,False)
        second=run(DAY+dt.timedelta(days=1),first,True)
        entry=second["detailHistory"][url]
        self.assertEqual(entry["lastReadOn"],DAY.isoformat())
        self.assertEqual(entry["lastAttemptOn"],"2026-12-18")
        self.assertEqual(entry["lastAttemptStatus"],"detail_held")
        self.assertEqual(second["detailCoverage"]["lastAttemptHeldCards"],1)
        self.assertEqual(second["detailCoverage"]["readCards"],1)
