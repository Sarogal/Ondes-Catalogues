"""Synthetic-only iCalendar parsing tests; no mailbox or network."""
import unittest
from unittest.mock import patch
from scripts import ondes_mail_calendar as cal

GO="grossesondes"
PO="ptitesondes"
KEY=b"k"*32


def event(uid="fixture-1@example.invalid",start="DTSTART:20270501T180000Z",
          summary="Concert punk",extra=()):
    return ["BEGIN:VEVENT","UID:"+uid,"DTSTAMP:20261208T100000Z",
            start,"SUMMARY:"+summary,*extra,"END:VEVENT"]


def fixture(*events,headers=()):
    return ("\r\n".join(["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//Fixture//FR",
                         *headers,*[line for e in events for line in e],
                         "END:VCALENDAR"])+"\r\n").encode("utf-8")


class CalendarTests(unittest.TestCase):
    def inspect(self,raw,app=GO,key=KEY):
        result=cal.analyze(raw,app,key)
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["senderAuthenticated"])
        self.assertFalse(result["publicUseVerified"])
        self.assertNotIn("example.invalid",repr(result))
        return result

    def test_multiple_explicit_events_and_timezone_conversion(self):
        raw=fixture(event(extra=("DTEND:20270501T210000Z",)),
                    event(uid="second@example.invalid",
                          start="DTSTART;TZID=Europe/Paris:20270502T213000",
                          extra=("DTEND;TZID=Europe/Paris:20270503T003000",)))
        result=self.inspect(raw)
        self.assertEqual(result["eventCount"],2)
        self.assertEqual(result["relevantEventCount"],2)
        a,b=result["events"]
        self.assertEqual((a["startDate"],a["startTime"],a["endTime"]),
                         ("2027-05-01","20:00:00","23:00:00"))
        self.assertEqual((b["startDate"],b["startTime"],b["endDate"]),
                         ("2027-05-02","21:30:00","2027-05-03"))
        self.assertNotEqual(a["uidFingerprint"],b["uidFingerprint"])
        self.assertTrue(result["documentAnalyzed"])
        self.assertEqual(result["classification"],"attachment_review")

    def test_all_day_exclusive_end_not_invented_time(self):
        row=self.inspect(fixture(event(start="DTSTART;VALUE=DATE:20270501",
            summary="Festival metal",extra=("DTEND;VALUE=DATE:20270504",))))["events"][0]
        self.assertTrue(row["allDay"])
        self.assertEqual(row["startDate"],"2027-05-01")
        self.assertEqual(row["endDateExclusive"],"2027-05-04")
        self.assertIsNone(row["startTime"])
        self.assertIsNone(row["endDate"])

    def test_explicit_revision_identity_only_not_event_update(self):
        first=self.inspect(fixture(event()))["events"][0]
        updated=self.inspect(fixture(event(start="DTSTART:20270503T180000Z",
                                          extra=("SEQUENCE:2",))))["events"][0]
        self.assertEqual(first["uidFingerprint"],updated["uidFingerprint"])
        self.assertEqual(updated["sequence"],2)
        self.assertNotEqual(first["startDate"],updated["startDate"])
        self.assertFalse(updated["publicationAllowed"])
        separate=self.inspect(fixture(event()),key=b"z"*32)["events"][0]
        self.assertNotEqual(first["uidFingerprint"],separate["uidFingerprint"])
        po=self.inspect(fixture(event(summary="Conte enfants")),PO)["events"][0]
        self.assertNotEqual(first["uidFingerprint"],po["uidFingerprint"])

    def test_editorial_separation_and_no_free_text_output(self):
        raw=fixture(event(summary="Concert punk",extra=(
            "LOCATION:Fixture venue",
            "URL:https://example.invalid/private-token",)),
            event(uid="children@example.invalid",summary="Conte enfants"))
        for app in (GO,PO):
            with self.subTest(app=app),patch("socket.create_connection",side_effect=AssertionError):
                result=self.inspect(raw,app)
                self.assertEqual(result["eventCount"],2)
                self.assertEqual(result["relevantEventCount"],1)
                self.assertEqual(len(result["events"]),1)
                self.assertNotIn("Fixture venue",repr(result))
                self.assertNotIn("private-token",repr(result))

    def test_folded_lines_and_restricted_whole_calendar(self):
        result=self.inspect(fixture(event(summary="Concert pu\r\n nk")))
        self.assertEqual(result["relevantEventCount"],1)
        for extra,reason in (
            (("CLASS:PRIVATE",),"restricted_notice"),
            (("CLASS:CONFIDENTIAL",),"restricted_notice"),
            (("DESCRIPTION:Embar\r\n go",),"restricted_notice"),
            (("DESCRIPTION:date de naissance 2020-05-01",),"child_privacy_risk"),
            (("STATUS:CANCELLED",),"event_change_unverified"),
            (("STATUS:TENTATIVE",),"event_change_unverified"),
        ):
            with self.subTest(reason=reason):
                result=self.inspect(fixture(event(),event(uid="second@example.invalid",extra=extra)))
                self.assertEqual(result["classification"],"quarantined")
                self.assertEqual(result["quarantineReason"],reason)
                self.assertEqual(result["events"],[])

    def test_recurrences_private_fields_and_alarms_are_held(self):
        for extra,reason in (
            (("RRULE:FREQ=DAILY;COUNT=1000",),"calendar_recurrence"),
            (("RECURRENCE-ID:20270501T180000Z",),"calendar_recurrence"),
            (("ATTENDEE:mailto:child@example.invalid",),"calendar_private_fields"),
            (("ORGANIZER:mailto:press@example.invalid",),"calendar_private_fields"),
            (("ATTACH:https://example.invalid/file",),"calendar_active_fields"),
            (("BEGIN:VALARM","ACTION:DISPLAY","END:VALARM"),"calendar_component"),
        ):
            with self.subTest(reason=reason):
                result=self.inspect(fixture(event(extra=extra)))
                self.assertEqual(result["quarantineReason"],reason)
                self.assertEqual(result["events"],[])

    def test_ambiguous_floating_nonexistent_and_unknown_timezones(self):
        for start in ("DTSTART:20270501T180000",
                      "DTSTART;TZID=Europe/Paris:20271031T023000",
                      "DTSTART;TZID=Europe/Paris:20270328T023000",
                      "DTSTART;TZID=Unknown/Zone:20270501T180000"):
            with self.subTest(start=start):
                result=self.inspect(fixture(event(start=start)))
                self.assertEqual(result["quarantineReason"],"calendar_timezone")

    def test_wrong_date_order_duplicate_uid_and_cancel_method(self):
        cases=[
            (fixture(event(extra=("DTEND:20270430T180000Z",))),"calendar_date_order"),
            (fixture(event(),event()),"calendar_duplicate_uid"),
            (fixture(event(),headers=("METHOD:CANCEL",)),"event_change_unverified"),
            (fixture(event(),headers=("METHOD:REQUEST",)),"event_change_unverified"),
            (fixture(event(extra=("DTSTART:20270503T180000Z",))),"calendar_field"),
        ]
        for raw,reason in cases:
            result=self.inspect(raw)
            self.assertEqual(result["quarantineReason"],reason)
            self.assertEqual(result["events"],[])

    def test_size_lines_event_budget_and_invalid_encoding(self):
        for raw,reason in (
            (b"x"*(cal.MAX_BYTES+1),"calendar_size"),
            (b"\xff\xfe","calendar_encoding"),
            (fixture(event(summary="x"*(cal.MAX_LINE+1))),"calendar_limit"),
            (fixture(*(event(uid=f"fixture-{i}@example.invalid")
                       for i in range(cal.MAX_EVENTS+1))),"calendar_limit"),
        ):
            result=self.inspect(raw)
            self.assertEqual(result["quarantineReason"],reason)
            self.assertEqual(result["events"],[])
