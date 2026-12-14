"""Direct public OpenAgenda source discovery stays in the existing lead lane."""
from datetime import date
import unittest
from automation.concerts import official_openagenda_source_discovery as d
from automation.concerts import national_openagenda_concert_candidates as n

TODAY=date(2026,12,14)
KEY="oa_pk_fake_read_key_for_offline_tests"
UID=12345678
SLUG="salle-exemple"


def event(**changes):
    row={"uid":8675309,"slug":"groupe-test",
         "state":2,"status":1,"removed":False,
         "title":{"fr":"Groupe Test + 1ère partie"},
         "description":"Concert rock garage",
         "location":{"name":"Salle Exemple","adminLevel4":"Douai",
                     "countryCode":"FR","postalCode":"59500"},
         "timings":[{"begin":"2027-02-04T20:00:00+01:00",
                     "end":"2027-02-04T22:00:00+01:00"}]}
    row.update(changes)
    return row


class DirectVenueOpenAgendaTests(unittest.TestCase):
    def test_uid_scoped_normal_lead_and_no_approval(self):
        projected=d.index_row(event(),UID,SLUG,TODAY)
        self.assertIsNotNone(projected)
        report=n.build({"events":[]},TODAY,slot=0,fetch=lambda *_:'{"results":[]}',
                       public_read_key=KEY,
                       direct_reader=lambda *_:{"status":"read","rows":[projected]})
        self.assertEqual(len(report["candidates"]),1)
        c=report["candidates"][0]
        self.assertEqual(c["source"],"agenda_officiel_openagenda")
        self.assertEqual(c["openAgendaUid"],str(UID))
        self.assertEqual(c["openAgendaEventUid"],"8675309")
        self.assertEqual(c["date"],"2027-02-04")
        self.assertEqual(c["reviewBucket"],"genre_tag_review")
        self.assertFalse(c["publicationAllowed"])
        self.assertEqual(c["classification"],[])
        self.assertNotIn("officialEvidence",c)
        self.assertEqual(report["odsCandidateCount"],0)
        self.assertEqual(report["directOpenAgenda"]["candidateCount"],1)
        self.assertEqual(report["directOpenAgenda"]["additionalCandidates"],1)

    def test_direct_and_index_alias_share_one_observation_without_rekeying(self):
        import json
        projected=d.index_row(event(),UID,SLUG,TODAY)
        indexed=dict(projected,canonicalurl="https://openagenda.com/fr/other-agenda/events/groupe-test")
        old=n.candidate(indexed,TODAY,set())
        report=n.build({"events":[]},TODAY,fetch=lambda *_:json.dumps({"results":[indexed]}),
                       public_read_key=KEY,direct_reader=lambda *_:{"status":"read","rows":[projected]})
        self.assertEqual(len(report["candidates"]),1)
        self.assertEqual(report["candidates"][0]["candidateId"],old["candidateId"])
        self.assertEqual(report["odsCandidateCount"],1)
        self.assertEqual(report["directOpenAgenda"]["candidateCount"],1)
        self.assertEqual(report["directOpenAgenda"]["additionalCandidates"],0)
        for changes in ({"uid":8675310},{"originagenda_uid":UID+1},
                        {"title_fr":"Different Band"},{"location_city":"Lille"},
                        {"location_name":"Other Room"},
                        {"firstdate_begin":"2027-02-05","lastdate_begin":"2027-02-05"}):
            with self.subTest(changes=changes):
                different=dict(projected,**changes)
                report=n.build({"events":[]},TODAY,
                    fetch=lambda *_:json.dumps({"results":[indexed]}),
                    public_read_key=KEY,direct_reader=lambda *_:{"status":"read","rows":[different]})
                self.assertEqual(len(report["candidates"]),2)
                self.assertEqual(report["directOpenAgenda"]["additionalCandidates"],1)

    def test_two_pages_and_no_secret_in_report(self):
        seen=[]
        def lookup(slug,key):
            self.assertEqual((slug,key),(SLUG,KEY))
            return {"slug":slug,"uid":UID}
        def reader(uid,key,after,size):
            seen.append(after)
            self.assertEqual((uid,key,size),(UID,KEY,d.PAGE_SIZE))
            return {"events":[event()],"after":["a"] if after is None else ["b"]}
        report=d.discover(TODAY,0,KEY,slugs=[SLUG],lookup=lookup,reader=reader)
        self.assertEqual(seen,[None,["a"]])
        self.assertEqual(report["pagesRead"],2)
        self.assertTrue(report["truncated"])
        self.assertEqual(len(report["rows"]),1)
        self.assertNotIn(KEY,str(report))

    def test_cancelled_invalid_identity_and_multiple_days_held(self):
        for row in (event(state=1),event(status=3),event(removed=True),
                    event(slug="../other"),event(originAgenda={"uid":42}),
                    event(timings=[{"begin":"2027-02-04T20:00:00",
                                    "end":"2027-02-04T22:00:00"}]),
                    event(timings=event()["timings"]+[
                        {"begin":"2027-02-05T20:00:00+01:00",
                         "end":"2027-02-05T22:00:00+01:00"}])):
            self.assertIsNone(d.index_row(row,UID,SLUG,TODAY))

    def test_unavailable_optional_route_does_not_replace_national_index(self):
        self.assertEqual(d.discover(TODAY,0,None)["status"],"not_configured")
        def unavailable(*_):
            raise TimeoutError("do not expose")
        report=n.build({"events":[]},TODAY,fetch=lambda *_:'{"results":[]}',
                       public_read_key=KEY,direct_reader=unavailable)
        self.assertEqual(report["directOpenAgenda"],{"status":"unavailable"})
        self.assertEqual(report["failedPublicIndexRequests"],0)
        self.assertFalse(report["publicationAllowed"])
