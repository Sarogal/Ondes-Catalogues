import unittest
from unittest.mock import patch
from radio_production_cutover_guard import check_authorization
from radio_daily_v9_generator import digest,encode

class ProductionCutoverGuardTests(unittest.TestCase):
    def setUp(self):
        self.doc={"release_sequence":10,"stations":[{"go_station_id":"a","logo":{"sha256":"1"*64}},
                  {"go_station_id":"b","logo":{"sha256":"1"*64}}]}
        self.body=encode(self.doc)
        self.rights={"schema_version":1,"candidate_sha256":digest(self.body),"reviewer":"test fixture only",
                     "records":[{"sha256":"1"*64,"station_ids":["a","b"],"basis":"documented_permission",
                        "evidence_sha256":"2"*64,"evidence_reference":"synthetic evidence"}]}
        self.pin=patch("radio_production_cutover_guard.validate_public_pin",return_value="3"*64)
        self.shape=patch("radio_production_cutover_guard.validate_shape")
        self.pin.start()
        self.shape.start()
        self.addCleanup(self.pin.stop)
        self.addCleanup(self.shape.stop)
    def run_check(self,*,alter=None):
        rb=encode(self.rights)
        args=dict(reviewed_commit="4"*40,source_sha="5"*64,approved_sha=digest(self.body),
                  approved_rights_sha=digest(rb),public_key="fixture",key_id="fixture")
        marker={"schema_version":1,"reviewed_commit":args["reviewed_commit"],
                "source_sha256":args["source_sha"],"candidate_sha256":args["approved_sha"],
                "rights_sha256":args["approved_rights_sha"],"key_fingerprint":"3"*64,
                "authorize_initial_production":True}
        if alter:
            alter(marker,args)
        return check_authorization(self.body,rb,marker,**args)
    def test_exact_review(self):
        r=self.run_check()
        self.assertEqual(r["owner_attested_artwork_count"],1)
        self.assertFalse(r["publication_performed"])
    def test_missing_approval(self):
        with self.assertRaisesRegex(ValueError,"authorization"):
            self.run_check(alter=lambda m,a:m.update(authorize_initial_production=False))
    def test_wrong_code(self):
        with self.assertRaisesRegex(ValueError,"authorization"):
            self.run_check(alter=lambda m,a:m.update(reviewed_commit="6"*40))
    def test_wrong_rights_hash(self):
        with self.assertRaisesRegex(ValueError,"rights review bytes"):
            self.run_check(alter=lambda m,a:a.update(approved_rights_sha="7"*64))
    def test_wrong_catalogue_hash(self):
        with self.assertRaisesRegex(ValueError,"catalogue bytes"):
            self.run_check(alter=lambda m,a:a.update(approved_sha="8"*64))
    def test_missing_review(self):
        self.rights["records"]=[]
        with self.assertRaisesRegex(ValueError,"incomplete"):
            self.run_check()
    def test_wrong_station_scope(self):
        self.rights["records"][0]["station_ids"]=["a"]
        with self.assertRaisesRegex(ValueError,"scope"):
            self.run_check()
    def test_unresolved_rights(self):
        self.rights["records"][0]["basis"]="permission_not_documented"
        with self.assertRaisesRegex(ValueError,"unresolved"):
            self.run_check()
    def test_duplicate_review(self):
        self.rights["records"]*=2
        with self.assertRaisesRegex(ValueError,"duplicate"):
            self.run_check()

class RetentionPolicyTests(unittest.TestCase):
    def setUp(self):
        from radio_production_cutover_guard import retention_scope
        self.doc={"release_sequence":11,"stations":[{"go_station_id":str(i),"logo":{"sha256":format(i%187,"064x")}} for i in range(263)]}
        self.body=encode(self.doc)
        self.sha=digest(self.body)
        self.receipt=dict(schema_version=2,candidate_sha256=self.sha,reviewer="test only",
             policy="retain_existing_artwork_pending_review",rights_verified=False,records=retention_scope(self.doc))
    def check(self,alter=None,*,source="5"*64):
        rb=encode(self.receipt)
        args=dict(reviewed_commit="4"*40,source_sha=source,approved_sha=self.sha,
                  approved_rights_sha=digest(rb),public_key="fixture",key_id="fixture")
        marker=dict(schema_version=2,reviewed_commit=args["reviewed_commit"],source_sha256=source,
            candidate_sha256=self.sha,rights_sha256=digest(rb),key_fingerprint="3"*64,
            authorize_initial_production=True,retain_existing_artwork_pending_review=True)
        if alter: alter(marker,args)
        with patch("radio_production_cutover_guard.validate_public_pin",return_value="3"*64), \
             patch("radio_production_cutover_guard.validate_shape"), \
             patch("radio_production_cutover_guard.RETAIN_SOURCE","5"*64), \
             patch("radio_production_cutover_guard.RETAIN_CANDIDATE",self.sha):
            return check_authorization(self.body,rb,marker,**args)
    def test_retention_is_not_rights_clearance(self):
        result=self.check()
        self.assertEqual(result["owner_retained_artwork_count"],187)
        self.assertEqual(result["owner_attested_artwork_count"],0)
        self.assertFalse(result["rights_verified"])
        self.assertFalse(result["publication_performed"])
    def test_explicit_owner_decision_required(self):
        with self.assertRaisesRegex(ValueError,"authorization"):
            self.check(lambda m,a:m.pop("retain_existing_artwork_pending_review"))
    def test_no_implicit_cutover(self):
        with self.assertRaisesRegex(ValueError,"authorization"):
            self.check(lambda m,a:m.update(authorize_initial_production=False))
    def test_wrong_source_rejected(self):
        with self.assertRaisesRegex(ValueError,"restricted"):
            self.check(source="6"*64)
    def test_no_false_rights_claim(self):
        self.receipt["rights_verified"]=True
        with self.assertRaisesRegex(ValueError,"retention decision"):
            self.check()
    def test_scope_cannot_change(self):
        self.receipt["records"][0]["station_ids"].pop()
        with self.assertRaisesRegex(ValueError,"retention decision"):
            self.check()
