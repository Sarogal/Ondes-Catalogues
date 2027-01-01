"""Offline independent review; no real source calls and no persistence."""
import copy
import unittest

from scripts import music_targeted_single_source_review as review
from scripts import music_private_single_source_registry as single
from scripts import music_international_admission_registry as international
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre
from test_music_targeted_admission_plan import DAY, lead, entry
from test_music_international_admission_contract import WD, Q, M, item


def inputs():
    return ({"schema": "grossesondes.concert.intake.v1",
             "items": {"one": lead("Example Band")}},
            {"schema": review.planner.NAME_SCHEMA, "publicationAllowed": False,
             "approvalsProposed": 0, "entries": {"one": entry("Example Band", Q)}},
            single.empty(), international.empty())


def directory(entity, *, qid=Q, collision=False):
    calls = []
    def request(params):
        calls.append(params.copy())
        if params["action"] == "wbsearchentities":
            rows = [{"id": qid, "label": "Example Band"}]
            if collision:
                rows.append({"id": "Q9", "label": "Example Band"})
            return {"search": rows}
        entities = {qid: copy.deepcopy(entity)}
        if collision:
            entities["Q9"] = dict(copy.deepcopy(entity), id="Q9")
        return {"entities": entities}
    return request, calls


def fresh():
    entity = copy.deepcopy(WD)
    entity["claims"].pop("P434")
    return entity


def run(args, request):
    before = copy.deepcopy(args)
    out = review.review(*args, today=DAY, request=request, genre_attested=genre)
    assert args == before
    return out


class TargetedSingleSourceReviewTests(unittest.TestCase):
    def test_proposes_from_fresh_raw_source_only(self):
        req, calls = directory(fresh())
        out = run(inputs(), req)
        self.assertEqual(out["status"], "admission_proposed")
        self.assertEqual(out["registry"]["artists"]["wikidata:"+Q]["genres"], ["heavy metal"])
        self.assertEqual([x["action"] for x in calls],
                         ["wbsearchentities", "wbsearchentities", "wbgetentities"])
        self.assertFalse(out["eventPublicationAllowed"])
        self.assertFalse(out["persistencePerformed"])

    def test_historical_priority_selects_one_target_but_requires_fresh_evidence(self):
        args=inputs()
        args[0]["items"].clear()
        args[1]["entries"]["other"]=entry("Recent Band","Q99")
        from test_music_targeted_admission_plan import historical_catalogue
        archive=historical_catalogue("Recent Band")
        archive["knownFestivals"].append(dict(archive["knownFestivals"][0],
            slug="larger-old-history", startDate="2001-06-01", endDate="2001-06-02",
            lineup=["Example Band","Other A","Other B"]))
        args=args+(None,archive)
        raw=fresh()
        raw["claims"].pop("P136")
        request,calls=directory(raw)
        out=run(args,request)
        self.assertEqual(out["status"],"evidence_unconfirmed")
        self.assertEqual(out["registry"],single.empty())
        self.assertEqual([x.get("search") for x in calls[:2]],["Example Band"]*2)
        self.assertEqual(len(calls),3)
        self.assertFalse(out["eventPublicationAllowed"])
        self.assertFalse(out["persistencePerformed"])
        request,calls=directory(fresh())
        out=run(args,request)
        self.assertEqual(out["status"],"admission_proposed")
        self.assertEqual(set(out["registry"]["artists"]),{"wikidata:"+Q})
        self.assertEqual(len(calls),3)
        self.assertFalse(out["persistencePerformed"])

    def test_new_cross_link_routes_to_reciprocal_without_admission(self):
        req, calls = directory(WD)
        out = run(inputs(), req)
        self.assertEqual(out["status"], "reciprocal_required")
        self.assertEqual(out["registry"], single.empty())
        self.assertEqual(len(calls), 3)

    def test_missing_current_genre_does_not_reuse_hint(self):
        raw = fresh()
        raw["claims"].pop("P136")
        out = run(inputs(), directory(raw)[0])
        self.assertEqual(out["status"], "evidence_unconfirmed")
        self.assertEqual(out["registry"], single.empty())

    def test_changed_identity_or_current_homonym_withheld(self):
        for req in (directory(dict(fresh(), id="Q7"), qid="Q7")[0],
                    directory(fresh(), collision=True)[0]):
            out = run(inputs(), req)
            self.assertEqual(out["status"], "identity_unconfirmed")
            self.assertEqual(out["registry"], single.empty())

    def test_no_due_or_reciprocal_plan_performs_zero_requests(self):
        for mode, status in (("absent", "not_due"), ("linked", "reciprocal_required"),
                             ("revoked", "not_due")):
            args = inputs()
            if mode == "absent":
                args[0]["items"].clear()
            elif mode == "linked":
                args[1]["entries"]["one"] = entry("Example Band", Q, [M])
            else:
                args[2]["revoked"] = ["wikidata:"+Q]
            out = run(args, lambda _: self.fail("no request permitted"))
            self.assertEqual(out["status"], status)

    def test_service_failure_propagates_without_retry(self):
        calls = []
        def unavailable(params):
            calls.append(params)
            raise TimeoutError("service unavailable")
        args = inputs()
        before = copy.deepcopy(args)
        with self.assertRaises(TimeoutError):
            run(args, unavailable)
        self.assertEqual(args, before)
        self.assertEqual(len(calls), 1)
