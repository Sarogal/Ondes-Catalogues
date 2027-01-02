import datetime as dt
import unittest
from scripts.music_motors_recheck_preview import preview

DAY = dt.date(2027, 1, 2)

def performer(name, identity="reviewed", admission="included"):
    return {"name": name, "reference": "fixture:" + name if identity == "reviewed" else None,
            "identity": identity, "admission": admission,
            "evidenceDigest": "fixture-evidence" if identity == "reviewed" else None}

def event(key, bill, day="2027-06-15", blockers=(), **kw):
    return {"eventKey": key, "date": day, "status": "pending_review",
            "bucket": "genre_unknown", "observationDigest": "fixture-observation",
            "bill": bill, "otherBlockers": list(blockers), **kw}

def run(*rows, **kw):
    return preview(list(rows), today=DAY, authority_current=True, limit=20, **kw)

class PreviewTests(unittest.TestCase):
    def test_nimes_fixture_admitted_names_new_venue_still_held(self):
        names = ["Slash feat. Myles Kennedy & The Conspirators", "Queens of the Stone Age",
                 "Alice Cooper", "ZZ Top", "Scorpions"]
        rows = [event(str(i), [performer(n)], blockers=["new_venue", "official_source_unverified"])
                for i,n in enumerate(names)]
        report = run(*rows)
        self.assertEqual(len(report["tasks"]), 5)
        for task in report["tasks"]:
            self.assertEqual(task["otherBlockers"], ["new_venue", "official_source_unverified"])
            self.assertFalse(task["eventPublicationAllowed"])
        self.assertFalse(report["persistencePerformed"])

    def test_missing_enrichment_solo_and_support_preserved(self):
        bill = [performer("Solo"), performer("Unknown support", "unresolved", "unknown")]
        report = run(event("one", bill))
        self.assertEqual(report["tasks"][0]["bill"], bill)

    def test_ambiguous_assassin_never_qualifies_by_name(self):
        self.assertEqual(run(event("assassin", [performer("Assassin", "ambiguous")]))["tasks"], [])

    def test_revoked_no_review(self):
        self.assertEqual(run(event("revoked", [performer("Act", admission="revoked")]))["tasks"], [])

    def test_new_admission_and_no_replay_without_changes(self):
        old = event("one", [performer("Act", admission="unknown")])
        self.assertEqual(run(old)["tasks"], [])
        new = event("one", [performer("Act")])
        token = run(new)["tasks"][0]["reviewToken"]
        self.assertEqual(run(new, previous_tokens={"one": token})["tasks"], [])
        new["observationDigest"] = "new-observation"
        self.assertEqual(len(run(new, previous_tokens={"one": token})["tasks"]), 1)

    def test_cancellation_duplicate_festival_overlap_and_expired(self):
        rows = [event(b, [performer("Act")], blockers=[b]) for b in
                ("cancelled", "possible_duplicate", "festival_overlap")]
        rows.append(event("past", [performer("Act")], day="2026-12-01"))
        self.assertEqual(run(*rows)["tasks"], [])

    def test_priority_and_limit(self):
        later = event("later", [performer("Act")], day="2027-07-01")
        sooner = event("sooner", [performer("Act")], day="2027-01-03")
        report = preview([later, sooner], today=DAY, authority_current=True, limit=1)
        self.assertEqual([x["eventKey"] for x in report["tasks"]], ["sooner"])

    def test_stale_and_duplicate_key_fail_closed(self):
        row = event("one", [performer("Act")])
        self.assertEqual(preview([row], today=DAY, authority_current=False, limit=2)["tasks"], [])
        with self.assertRaises(ValueError):
            run(row, row)

if __name__ == "__main__":
    unittest.main()
