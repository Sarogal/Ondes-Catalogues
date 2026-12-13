"""Fictional registry data only; no organizer communication or DNS."""
import copy
from pathlib import Path
import tempfile
import unittest

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as org

GO="grossesondes"
PO="ptitesondes"
KEY=b"k"*32
OTHER=b"z"*32
DAY="2026-12-08"
ORG={"id":"fixture-promoter","name":"Fixture Promoter","aliases":["Fixture"],
     "officialSite":"https://scene.example.invalid/",
     "domains":["scene.example.invalid"],"addresses":["press@scene.example.invalid"],
     "organizationType":"promoter","geographicScope":"regional",
     "officialSources":["https://scene.example.invalid/agenda"]}
SENDER=ORG["addresses"][0]


def entry(action,*,app=GO,organization=None,oid=ORG["id"],day=DAY,evidence=None):
    return {"action":action,"app":app,"organization":organization,
            "organizationId":oid,"checkedAt":day,"evidence":evidence}


def evidence(day=DAY):
    return {"method":"official_site_contact","referenceFingerprint":"a"*64,"checkedAt":day}


class OrganizerRegistryTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path=Path(self.folder.name)/"go.sqlite"
        self.db=collector.open_state(self.path,GO,KEY)
        self.addCleanup(self.db.close)
        org.initialize(self.db,GO,KEY)

    def record(self,value):
        org.record(self.db,GO,KEY,value)

    def lookup(self,sender=SENDER):
        result=org.lookup(self.db,GO,KEY,sender)
        for flag in ("senderAuthenticated","publicUseVerified","publicationAllowed"):
            self.assertFalse(result[flag])
        self.assertNotIn(SENDER,repr(result))
        return result

    def register(self):
        self.record(entry("register",organization=ORG))

    def test_candidate_verified_identity_never_authenticates_message(self):
        self.assertEqual(self.lookup()["identityStatus"],"unknown")
        self.register()
        self.assertEqual(self.lookup()["identityStatus"],"candidate")
        self.assertEqual(self.lookup()["identityLevel"],0)
        self.record(entry("verify_identity",evidence=evidence()))
        self.assertEqual(self.lookup()["identityStatus"],"identified")
        self.assertEqual(self.lookup()["identityLevel"],1)
        self.assertEqual(self.lookup("other@scene.example.invalid")["identityStatus"],"unknown")
        self.assertEqual(self.lookup("press@sub.scene.example.invalid")["identityStatus"],"unknown")

    def test_revoke_persists_after_reopen_and_cannot_reactivate(self):
        self.register()
        self.record(entry("verify_identity",evidence=evidence()))
        self.record(entry("revoke",day="2026-12-09"))
        other=collector.open_state(self.path,GO,KEY)
        try:
            self.assertEqual(org.lookup(other,GO,KEY,SENDER)["identityStatus"],"revoked")
            self.assertEqual(org.lookup(other,GO,KEY,SENDER)["identityLevel"],0)
        finally:
            other.close()
        for value in (entry("register",organization=ORG),
                      entry("verify_identity",day="2026-12-10",evidence=evidence("2026-12-10"))):
            with self.assertRaisesRegex(org.RegistryError,"registry_write_held"):
                self.record(value)
        self.assertEqual(self.lookup()["identityStatus"],"revoked")
        self.assertEqual(self.db.execute("SELECT count(*) FROM organizer_history").fetchone()[0],3)

    def test_cross_app_and_wrong_key_denied(self):
        self.register()
        for app,key in ((PO,KEY),(GO,OTHER)):
            self.assertEqual(org.lookup(self.db,app,key,SENDER)["identityStatus"],"registry_held")
            with self.assertRaises(org.RegistryError):
                org.initialize(self.db,app,key)
            with self.assertRaises(org.RegistryError):
                org.record(self.db,app,key,entry("register",organization=ORG))
        self.assertEqual(self.lookup()["identityStatus"],"candidate")
        po=collector.open_state(Path(self.folder.name)/"po.sqlite",PO,OTHER)
        try:
            org.initialize(po,PO,OTHER)
            self.assertEqual(org.lookup(po,PO,OTHER,SENDER)["identityStatus"],"unknown")
            with self.assertRaises(org.RegistryError):
                org.record(po,PO,OTHER,entry("register",app=PO,organization=ORG))
            library={**ORG,"organizationType":"library"}
            org.record(po,PO,OTHER,entry("register",app=PO,organization=library))
            self.assertEqual(org.lookup(po,PO,OTHER,SENDER)["identityStatus"],"candidate")
        finally:
            po.close()

    def test_collision_and_invalid_evidence_rollback(self):
        self.register()
        rival={**ORG,"id":"fixture-other"}
        for value in (entry("register",organization=rival,oid=rival["id"]),
                      entry("verify_identity",evidence=None),
                      entry("verify_identity",evidence={**evidence(),"method":"mail_claim"}),
                      entry("verify_identity",day="2026-12-07",evidence=evidence("2026-12-07")),
                      entry("trust_maximum")):
            with self.assertRaises(org.RegistryError):
                self.record(value)
        self.assertEqual(self.db.execute("SELECT count(*) FROM organizer_history").fetchone()[0],1)
        self.assertEqual(self.lookup()["identityLevel"],0)

    def test_unsafe_registry_fields_refused(self):
        for change in ({"officialSite":"https://scene.example.invalid/?token=secret"},
                       {"domains":["scene.example.invalid"],"addresses":["press@other.invalid"]},
                       {"officialSources":["https://unknown.example.invalid/"]},
                       {"addresses":["a..b@scene.example.invalid"]},
                       {"officialSite":"http://scene.example.invalid/"},
                       {"identityLevel":3}):
            with self.subTest(change=change),self.assertRaises(org.RegistryError):
                self.record(entry("register",organization={**ORG,**change}))
        self.assertEqual(self.lookup()["identityStatus"],"unknown")

    def test_altered_history_or_head_fails_closed(self):
        self.register()
        self.record(entry("verify_identity",evidence=evidence()))
        self.db.execute("UPDATE organizer_history SET digest=? WHERE number=2",("b"*64,))
        self.db.commit()
        self.assertEqual(self.lookup()["identityStatus"],"registry_held")
        with self.assertRaises(org.RegistryError):
            self.record(entry("revoke"))

    def test_truncation_detected_with_unchanged_head(self):
        self.register()
        self.record(entry("verify_identity",evidence=evidence()))
        self.db.execute("DELETE FROM organizer_history WHERE number=2")
        self.db.commit()
        self.assertEqual(self.lookup()["identityStatus"],"registry_held")

    def test_exact_address_case_and_no_display_name(self):
        self.register()
        self.record(entry("verify_identity",evidence=evidence()))
        self.assertEqual(self.lookup("press@SCENE.EXAMPLE.INVALID")["identityStatus"],"identified")
        self.assertEqual(self.lookup("PRESS@scene.example.invalid")["identityStatus"],"unknown")
        self.assertEqual(self.lookup("Fixture <"+SENDER+">")["identityStatus"],"registry_held")

    def test_no_trust_from_forged_message_headers(self):
        raw=(b"From: press@scene.example.invalid\r\n"
             b"Authentication-Results: forged.invalid; dkim=pass; spf=pass; dmarc=pass\r\n"
             b"Subject: Concert\r\n\r\nConcert 2027-05-01\r\n")
        self.register()
        self.record(entry("verify_identity",evidence=evidence()))
        hint=collector.inspect(raw,GO,KEY)
        self.assertFalse(hint["senderAuthenticated"])
        self.assertFalse(hint["publicationAllowed"])
