"""Edition trust policy is explicit and cannot confer event authority."""
import copy
import datetime as dt
import json
from pathlib import Path
import unittest

from scripts import music_festival_trust_policy as trust

TODAY = dt.date(2026, 12, 17)
ROOT = Path(__file__).resolve().parents[1]


def fixture():
    return json.loads((ROOT / "automation/music/festival-trust-policy.json").read_text())


def festival(entry):
    return dict(entry, status="Confirmé", lineup=["A", "B", "a"])


class FestivalTrustTests(unittest.TestCase):
    def test_six_reviewed_editions(self):
        p = fixture()
        entries = trust.validate(p)
        self.assertEqual(len(entries), 6)
        self.assertEqual(sum(r["scopePolicy"] == "specialized_scope_candidate"
                             for r in entries.values()), 4)
        for row in p["editions"]:
            self.assertEqual(trust.classify(festival(row), entries, today=TODAY),
                             row["scopePolicy"])

    def test_no_trust_transfer_across_editions_or_sites(self):
        p = fixture()
        entries = trust.validate(p)
        row = festival(p["editions"][0])
        for change in ({"endDate":"2027-06-21"}, {"slug":"new"},
                       {"officialSite":"https://other.example/"},
                       {"status":"Annulé"}):
            self.assertEqual(trust.classify(dict(row, **change), entries, today=TODAY),
                             "unreviewed")
        self.assertEqual(trust.classify(row, entries, today=TODAY-dt.timedelta(days=1)),
                         "unreviewed")

    def test_reject_duplicate_and_untrusted_origin(self):
        p = fixture()
        p["editions"].append(copy.deepcopy(p["editions"][0]))
        with self.assertRaises(ValueError):
            trust.validate(p)
        p = fixture()
        p["editions"][0]["reviewUrl"] = "https://unrelated.example/"
        with self.assertRaises(ValueError):
            trust.validate(p)

    def test_no_authority_and_nominal_counts(self):
        p = fixture()
        row = festival(p["editions"][0])
        r = trust.summarize({"schema":1,"festivals":[row]}, p, today=TODAY)
        self.assertFalse(r["admissionAllowed"])
        self.assertFalse(r["eventPublicationAllowed"])
        self.assertEqual(r["counts"]["individual_genre_required"]["lineupSlots"],2)
        p["admissionAllowed"] = True
        with self.assertRaises(ValueError):
            trust.validate(p)


if __name__ == "__main__":
    unittest.main()
