"""Offline reduced fixtures reflecting visible Hellfest page shapes."""
import datetime as dt
import unittest

from scripts import grossesondes_linked_stage_roster_audit as audit

START, END = dt.date(2027,6,17),dt.date(2027,6,20)
INDEX = """<main><p>hellfest 2027</p><h1>Line-Up</h1>
<a href="/artiste/billy-talent">BILLY TALENT</a>
<a href="/artiste/the-interrupters">THE INTERRUPTERS</a></main>"""
URL = "https://hellfest.fr/artiste/billy-talent"
PAGE = """<main><h1>BILLY TALENT</h1><p>PUNK ROCK</p><p>CANADA</p>
<p>jeudi 17 juin</p><p>MAINSTAGE 1</p><p>Biography mentions someone else.</p>
<h3>sur la même scène</h3><div>
<a href="/artiste/gojira">GOJIRA MAINSTAGE 1 dimanche 20 juin DEATH METAL PROGRESSIF</a>
<a href="/artiste/the-interrupters">THE INTERRUPTERS MAINSTAGE 1 jeudi 17 juin SKA PUNK</a>
</div><h2>Other news</h2><a href="/artiste/other">OTHER MAINSTAGE 1 jeudi 17 juin PUNK</a></main>"""


class LinkedStageRosterAuditTests(unittest.TestCase):
    def run_audit(self, page=PAGE, index=INDEX):
        return audit.audit(index,{URL:page},["BILLY TALENT","THE INTERRUPTERS"],
                           start=START,end=END)

    def test_related_lead_is_not_publication(self):
        r=self.run_audit()
        self.assertEqual(r["indexProfiles"],2)
        self.assertEqual(r["relatedProfiles"],2)
        self.assertEqual(r["newNameHints"],1)
        self.assertEqual(r["leads"][0]["name"],"GOJIRA")
        self.assertFalse(r["publicationAllowed"])

    def test_wrong_seed_or_missing_section_refused(self):
        for page in (PAGE.replace("BILLY TALENT","OTHER"),
                     PAGE.replace("sur la même scène","other artists")):
            with self.assertRaises(ValueError):
                self.run_audit(page)

    def test_foreign_urls_and_wrong_days_ignored(self):
        r=self.run_audit(PAGE.replace('href="/artiste/gojira"','href="https://else.example/artiste/gojira"')
                         .replace("jeudi 17 juin SKA PUNK","jeudi 24 juin SKA PUNK"))
        self.assertEqual(r["relatedProfiles"],0)

    def test_hidden_and_other_sections_ignored(self):
        r=self.run_audit(PAGE.replace("<div>","<div hidden>"))
        self.assertEqual(r["relatedProfiles"],0)

    def test_large_index_allowed_but_bounded(self):
        def index(n):
            return '<p>hellfest 2027</p><h1>Line-Up</h1>'+''.join(
                f'<a href="/artiste/band-{i}">Example {i}</a>' for i in range(n))
        self.assertEqual(len(audit.index_links(index(300),year=2027)),300)
        with self.assertRaises(ValueError):
            audit.index_links(index(351),year=2027)


class LiveStageAuditTests(unittest.TestCase):
    def setUp(self):
        self.row = {"officialSite":"https://hellfest.fr/","status":"Confirmé",
                    "startDate":START.isoformat(),"endDate":END.isoformat(),
                    "lineup":["BILLY TALENT","THE INTERRUPTERS"]}
        self.calls = []
        self.today = dt.date(2026,12,17)

    class HTTPError(ValueError):
        pass

    def run_live(self, responses, **kwargs):
        def fetch(url, **options):
            self.calls.append((url, options))
            value = responses[url]
            if isinstance(value, Exception):
                raise value
            return value
        return audit.live_audit(self.row,today=self.today,fetch=fetch,
                                http_error=self.HTTPError,**kwargs)

    def test_exact_seed_and_read_only_report(self):
        report = self.run_live({audit.PROGRAMME:INDEX,URL:PAGE},
                               limit=1,seed_name="Billy Talent")
        self.assertEqual(report["status"],"observations_ready")
        self.assertEqual(report["newNameHints"],1)
        self.assertEqual(report["profilesAttempted"],1)
        self.assertNotIn("leads",report)
        self.assertFalse(report["publicationAllowed"])
        self.assertEqual(self.calls,[(audit.PROGRAMME,{"max_redirects":1}),
                                     (URL,{"max_redirects":0})])

    def test_service_hold_stops_without_retry(self):
        report = self.run_live({audit.PROGRAMME:INDEX,URL:self.HTTPError()},
                               limit=2,seed_name="Billy Talent")
        self.assertEqual(report["status"],"service_held")
        self.assertTrue(report["serviceHeld"])
        self.assertEqual(report["profilesAttempted"],1)
        self.assertEqual(len(self.calls),2)

    def test_index_hold_and_unrecognized_index_are_distinct(self):
        report=self.run_live({audit.PROGRAMME:self.HTTPError()})
        self.assertEqual(report["status"],"service_held")
        self.assertEqual(report["profilesAttempted"],0)
        report=self.run_live({audit.PROGRAMME:"<main>Not a programme</main>"})
        self.assertEqual(report["status"],"index_unverified")

    def test_seed_must_be_observed(self):
        report=self.run_live({audit.PROGRAMME:INDEX},seed_name="Unknown")
        self.assertEqual(report["status"],"seed_unverified")
        self.assertEqual(len(self.calls),1)

    def test_unrecognized_profile_not_zero_missing(self):
        report=self.run_live({audit.PROGRAMME:INDEX,URL:"<main>Unknown</main>"},
                             limit=1,seed_name="Billy Talent")
        self.assertEqual(report["status"],"profiles_unverified")
        self.assertEqual(report["profilesRefused"],1)

    def test_no_related_profiles_distinct_from_verified_leads(self):
        report=self.run_live({audit.PROGRAMME:INDEX,
                              URL:PAGE.replace("<div>","<div hidden>")},
                             limit=1,seed_name="Billy Talent")
        self.assertEqual(report["status"],"no_related_profiles")
        self.assertEqual(report["seedProfilesRead"],1)


    def test_transport_refusals_classified_without_raw_text(self):
        for exc, reason in ((ValueError("Compressed HTML not allowed"), "content_encoding_refused"),
                            (ValueError("Forbidden or excessive redirect"), "redirect_refused"),
                            (ValueError("private token example"), "transport_validation_refused"),
                            (TimeoutError("secret URL"), "timeout")):
            report = self.run_live({audit.PROGRAMME:exc})
            self.assertEqual(report["status"],"index_fetch_refused")
            self.assertEqual(report["indexTransportReason"],reason)
            self.assertNotIn("private token",str(report))
            self.assertNotIn("secret URL",str(report))

    def test_size_error_is_distinct_without_increasing_limit(self):
        class OfficialHTMLSizeError(ValueError):
            pass
        report=self.run_live({audit.PROGRAMME:OfficialHTMLSizeError("large")})
        self.assertEqual(report["indexTransportReason"],"html_size_limit")
        self.assertEqual(report["profilesAttempted"],0)


class BrowserStageAuditTests(unittest.TestCase):
    class BrowserError(ValueError):
        def __init__(self,reason):
            self.reason=reason

    def test_browser_reads_only_index_and_observed_seed(self):
        calls=[]
        def render(url):
            calls.append(url)
            return {audit.PROGRAMME:INDEX,URL:PAGE}[url]
        row={"officialSite":"https://hellfest.fr/","status":"Confirmé",
             "startDate":START.isoformat(),"endDate":END.isoformat(),
             "lineup":["BILLY TALENT","THE INTERRUPTERS"]}
        report=audit.live_audit(row,today=dt.date(2026,12,17),
                  fetch=audit.browser_fetcher(render,self.BrowserError),
                  http_error=audit.BrowserAuditHold,limit=1,seed_name="Billy Talent")
        self.assertEqual(calls,[audit.PROGRAMME,URL])
        self.assertEqual(report["status"],"observations_ready")
        self.assertEqual(report["newNameHints"],1)
        self.assertFalse(report["publicationAllowed"])

    def test_browser_refuses_untrusted_url_and_multibyte_oversize(self):
        calls=[]
        def render(url):
            calls.append(url)
            return "é"*(audit.MAX_HTML//2+1)
        fetch=audit.browser_fetcher(render,self.BrowserError)
        for url in ("https://other.example/artiste/band",
                    "https://hellfest.fr/infos", "https://hellfest.fr/artiste/band?x=1"):
            with self.assertRaises(ValueError):
                fetch(url,max_redirects=0)
        self.assertEqual(calls,[])
        with self.assertRaises(ValueError):
            fetch(audit.PROGRAMME,max_redirects=1)
        self.assertEqual(calls,[audit.PROGRAMME])

    def test_browser_rate_limit_never_falls_back(self):
        calls=[]
        def render(url):
            calls.append(url)
            raise self.BrowserError("http_429")
        row={"officialSite":"https://hellfest.fr/","status":"Confirmé",
             "startDate":START.isoformat(),"endDate":END.isoformat(),
             "lineup":[]}
        report=audit.live_audit(row,today=dt.date(2026,12,17),
                  fetch=audit.browser_fetcher(render,self.BrowserError),
                  http_error=audit.BrowserAuditHold,limit=1)
        self.assertEqual(report["status"],"service_held")
        self.assertEqual(report["httpStatus"],429)
        self.assertEqual(calls,[audit.PROGRAMME])

    def test_browser_diagnostics_are_bounded(self):
        for reason in ("dom_compaction_insufficient","private remote details"):
            def render(url):
                raise self.BrowserError(reason)
            fetch=audit.browser_fetcher(render,self.BrowserError)
            with self.assertRaises(audit.BrowserAuditRefused) as exc:
                fetch(audit.PROGRAMME,max_redirects=1)
            self.assertEqual(audit.transport_reason(exc.exception),
                             reason if reason=="dom_compaction_insufficient" else "browser_error")


if __name__ == "__main__":
    unittest.main()
