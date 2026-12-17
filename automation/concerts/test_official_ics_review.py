"""Read-only iCalendar evidence tests based on observed feed fields."""
import datetime as dt
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parent))
import official_ics_review as p

URL = "https://example.org/agenda/ical/"
TODAY = dt.date(2026, 12, 17)
HEADER = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nMETHOD:PUBLISH\r\nX-WR-TIMEZONE:Europe/Paris\r\n"


def event(uid="event-1@example.org", start="DTSTART:20270123T200000",
          extra="", title="Example + Support"):
    return ("BEGIN:VEVENT\r\nUID:"+uid+"\r\nSUMMARY:"+title+"\r\n"+start+"\r\n"
            "URL:https://example.org/evenement/example/\r\n"
            "DESCRIPTION:Une description longue\r\n et repliée\\, sans publication.\r\n"
            "LAST-MODIFIED:20261216T184036\r\nCATEGORIES:Concert\r\n"+extra+"END:VEVENT\r\n")


def feed(*events, header=HEADER):
    return header+"".join(events)+"END:VCALENDAR"


class OfficialCalendarReviewTests(unittest.TestCase):
    def test_calendar_declared_zone_and_floating_revision(self):
        r=p.review(feed(event(extra="DTEND:20270123T235900\r\n")), URL, TODAY)
        self.assertEqual(r["calendarTimezone"], "Europe/Paris")
        row=r["rows"][0]
        self.assertEqual(row["start"]["time"], "20:00:00")
        self.assertEqual(row["start"]["clockSource"], "calendar_declared_floating")
        self.assertEqual(row["start"]["utc"], "2027-01-23T19:00:00+00:00")
        self.assertEqual(row["end"]["time"], "23:59:00")
        self.assertFalse(row["lastModified"]["utcDeclared"])
        self.assertIsNone(row["sequence"])
        self.assertIsNone(row["status"])
        self.assertTrue(row["descriptionPresent"])
        self.assertNotIn("DESCRIPTION", row)
        self.assertTrue(row["genreToConfirm"])
        self.assertFalse(row["publicationAllowed"])

    def test_utc_conversion_across_midnight_and_all_day(self):
        r=p.review(feed(event(start="DTSTART:20270123T233000Z"),
                        event(uid="other", start="DTSTART;VALUE=DATE:20270125",
                              extra="DTEND;VALUE=DATE:20270126\r\n")), URL, TODAY)
        self.assertEqual(r["rows"][0]["start"]["date"], "2027-01-24")
        self.assertEqual(r["rows"][0]["start"]["time"], "00:30:00")
        self.assertTrue(r["rows"][1]["endExclusiveDate"])
        self.assertIsNone(r["rows"][1]["start"]["time"])

    def test_dst_gaps_and_folds_held(self):
        r=p.review(feed(event(start="DTSTART;TZID=Europe/Paris:20270328T023000"),
                        event(uid="other", start="DTSTART;TZID=Europe/Paris:20271031T023000")), URL, TODAY)
        self.assertEqual(r["rows"], [])
        self.assertEqual(r["held"], {"invalid_or_ambiguous_event":2})

    def test_unresolved_floating_time_is_not_utc(self):
        header="BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        row=p.review(feed(event(), header=header), URL, TODAY)["rows"][0]
        self.assertEqual(row["start"]["clockSource"], "floating_unresolved")
        self.assertNotIn("utc", row["start"])

    def test_recurring_duplicate_and_missing_uid_held(self):
        r=p.review(feed(event(), event(), event(uid=""), event(uid="recurring", extra="RRULE:FREQ=WEEKLY\r\n")), URL, TODAY)
        self.assertEqual(r["rows"], [])
        self.assertEqual(r["held"], {"missing_or_duplicate_uid":3,"recurring_or_exception":1})

    def test_uid_stable_across_reschedule_and_sequence_changes(self):
        old=p.review(feed(event(extra="SEQUENCE:2\r\n")), URL, TODAY)
        new=p.review(feed(event(start="DTSTART:20270124T200000", extra="SEQUENCE:3\r\n")), URL, TODAY)
        self.assertEqual(old["rows"][0]["uidKey"], new["rows"][0]["uidKey"])
        self.assertEqual(p.compare(old,new)[0]["reason"], "CHANGED_REVIEW")
        self.assertEqual(p.compare(new,old)[0]["reason"], "SEQUENCE_REGRESSION_HOLD")
        empty=p.review(feed(), URL, TODAY)
        self.assertEqual(p.compare(old,empty)[0]["reason"], "MISSING_NOT_CANCELLATION")
        cancel=p.review(feed(event(extra="SEQUENCE:3\r\nSTATUS:CANCELLED\r\n")), URL, TODAY)
        self.assertEqual(p.compare(old,cancel)[0]["reason"], "CANCELLATION_REVIEW")

    def test_offsite_and_tracking_links_rejected(self):
        raw=feed(event())
        for bad in ("https://other.example/event", "https://example.org/evenement/x?token=abc",
                    "https://example.org/agenda/ical/"):
            row=p.review(raw.replace("https://example.org/evenement/example/",bad), URL,TODAY)["rows"][0]
            self.assertIsNone(row["sourceUrl"])

    def test_incomplete_duplicate_property_and_invalid_end_fail_closed(self):
        for raw in (feed(event()).replace("END:VCALENDAR",""), feed(event(extra="SUMMARY:Other\r\n")),
                    feed(event())+ "\r\n"+feed(event())):
            with self.assertRaises(ValueError):
                p.review(raw,URL,TODAY)
        r=p.review(feed(event(extra="DTEND:20270122T200000\r\n")),URL,TODAY)
        self.assertEqual(r["held"], {"invalid_or_ambiguous_event":1})
