import datetime as dt
from email.message import EmailMessage
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as organizers
from scripts import ondes_mail_fixture_cycle as fixture
from scripts import ondes_mail_spreadsheet_proofs as proof
from scripts import ondes_mail_spreadsheet_events as events
from tests.test_ondes_mail_xlsx_cells import fixture as workbook
from tests.test_ondes_mail_spreadsheet_events import row,sheet

GO="grossesondes"
PO="ptitesondes"
KEY=b"k"*32
NOW=dt.datetime(2027,1,1,tzinfo=dt.timezone.utc)
CSV=b"Type;Date;Groupe;Salle;Ville\nConcert;2027-05-01;Fixture Alpha;Salle A;Ville A"
CHANGE=b"Type;Statut;Date initiale;Groupe;Salle;Ville;Nouvelle date\nConcert;Report\xc3\xa9;2027-05-01;Fixture Alpha;Salle A;Ville A;2027-06-01"


def mail(data=CSV,mime="text/csv",name="programme.csv",subject="Fixture",body="Programme"):
    message=EmailMessage()
    message["From"]="fixture@example.invalid"
    message["Subject"]=subject
    message.set_content(body)
    main,sub=mime.split("/")
    message.add_attachment(data,maintype=main,subtype=sub,filename=name)
    return message.as_bytes()


class SpreadsheetProofTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.db=collector.open_state(Path(d.name)/"go.sqlite",GO,KEY)
        self.addCleanup(self.db.close)
        organizers.initialize(self.db,GO,KEY)
        fixture.initialize(self.db,GO,KEY)
        proof.initialize(self.db,GO,KEY)

    def source(self,raw=None,epoch=8):
        return fixture.FixtureSource(epoch,{1:mail() if raw is None else raw})

    def put(self,source,mode="discovery",now=NOW,app=GO,key=KEY):
        r=proof.record(self.db,app,key,source,uid=1,mode=mode,now=now)
        self.assertFalse(r["publicationAllowed"])
        self.assertFalse(r["receiptVerified"])
        self.assertFalse(r["senderAuthenticated"])
        self.assertEqual(r["productionWrites"],0)
        return r

    def replay(self,source,mode="discovery",now=NOW):
        return proof.replay(self.db,GO,KEY,source,uid=1,mode=mode,now=now)

    def rows(self):
        return self.db.execute("SELECT id,payload,tag,expires FROM fixture_spreadsheet_proofs").fetchall()

    def test_durable_proofs_and_exact_replay(self):
        s=self.source()
        r=self.put(s)
        self.assertEqual(r["newBatches"],1,r)
        self.assertEqual(r["fieldProofs"],5)
        self.assertEqual(self.replay(s)["verifiedFields"],5)
        self.assertEqual(self.put(s)["duplicateBatches"],1)
        payload=self.rows()[0][1]
        for secret in (b"Fixture Alpha",b"2027-05-01",b"programme.csv",b"fixture@example.invalid",CSV):
            self.assertNotIn(secret,payload)
        self.assertEqual(self.db.execute("SELECT count(*) FROM mail_referrals").fetchone()[0],0)

    def test_explicit_coordinates_bound(self):
        s=self.source()
        self.put(s)
        saved=proof.decode(self.rows()[0],GO,KEY)
        fields=saved["claims"][0]["origins"][0]
        self.assertEqual(next(x["coordinate"] for x in fields if x["field"]=="artists"),
                         {"sheetIndex":1,"row":2,"column":3})
        self.assertEqual(len({x["proof"] for x in fields}),5)

    def test_message_change_and_epoch_change(self):
        raw=mail()
        self.put(self.source(raw))
        self.assertEqual(self.replay(self.source(mail(subject="Changed")))["status"],"held")
        self.assertEqual(self.replay(self.source(raw,9))["status"],"held")
        self.assertEqual(self.put(self.source(raw,9))["status"],"held")
        self.assertEqual(len(self.rows()),1)

    def test_account_and_key_isolation(self):
        s=self.source()
        self.assertEqual(self.put(s,app=PO)["status"],"held")
        self.assertEqual(self.put(s,key=b"x"*32)["status"],"held")
        self.assertEqual(self.rows(),[])

    def test_seal_tamper(self):
        s=self.source()
        self.put(s)
        self.db.execute("UPDATE fixture_spreadsheet_proofs SET tag=?",("0"*64,))
        self.db.commit()
        self.assertEqual(self.replay(s)["status"],"held")
        self.assertEqual(self.put(s)["status"],"held")

    def test_change_separate_mode(self):
        s=self.source(mail(CHANGE))
        self.assertEqual(self.put(s)["status"],"held")
        r=self.put(s,"changes")
        self.assertEqual(r["fieldProofs"],7,r)
        self.assertEqual(self.replay(s,"changes")["verifiedFields"],7)
        self.assertEqual(self.replay(s)["status"],"held")

    def test_provenance_of_explicit_merge(self):
        h=["Type","Date","Groupe","Salle","Ville"]
        a=["Concert","2027-05-01","Fixture Alpha","Salle A","Ville A"]
        b=["Concert",None,"Fixture Beta","Salle B","Ville B"]
        data=workbook(sheet1=sheet(row(1,h),row(2,a),row(3,b))+
                      '<mergeCells count="1"><mergeCell ref="B2:B3"/></mergeCells>')
        s=self.source(mail(data,"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet","programme.xlsx"))
        self.assertEqual(self.put(s)["newBatches"],1)
        saved=proof.decode(self.rows()[0],GO,KEY)
        origin=next(x["coordinate"] for x in saved["claims"][1]["origins"][0] if x["field"]=="date")
        self.assertEqual(origin["row"],2)
        self.assertEqual(origin["targetRow"],3)
        self.assertEqual(self.replay(s)["verifiedFields"],10)

    def test_restricted_envelope_and_mime_mismatch(self):
        for raw in (mail(subject="Embargo"),mail(body="Usage interne"),
                    mail(name="programme.xls"),mail(name="../programme.csv")):
            self.assertEqual(self.put(self.source(raw))["status"],"held")
        self.assertEqual(self.rows(),[])

    def test_expiration_purge_no_mail_delete(self):
        s=self.source()
        self.put(s)
        later=NOW+dt.timedelta(days=30)
        self.assertEqual(self.replay(s,now=later)["status"],"held")
        self.assertEqual(self.put(s,now=later)["status"],"held")
        r=proof.purge(self.db,GO,KEY,now=later)
        self.assertEqual(r["removed"],1)
        self.assertEqual(r["mailDeleted"],0)
        self.assertEqual(self.rows(),[])

    def test_purge_limit_and_integrity_before_any_deletion(self):
        for i in range(3):
            self.put(self.source(mail(subject="Fixture "+str(i))))
        self.assertEqual(len(self.rows()),3)
        later=NOW+dt.timedelta(days=30)
        with patch.object(proof.lifecycle,"MAX_PURGE",1):
            self.assertEqual(proof.purge(self.db,GO,KEY,now=later)["removed"],1)
            self.assertEqual(len(self.rows()),2)
            self.db.execute("UPDATE fixture_spreadsheet_proofs SET tag=? WHERE id=(SELECT max(id) FROM fixture_spreadsheet_proofs)",("0"*64,))
            self.db.commit()
            self.assertEqual(proof.purge(self.db,GO,KEY,now=later)["status"],"held")
            self.assertEqual(len(self.rows()),2)

    def test_nonfixture_and_missing_marker(self):
        self.assertEqual(self.put(object())["status"],"held")
        self.db.execute("DELETE FROM fixture_cycle_marker")
        self.db.commit()
        self.assertEqual(self.put(self.source())["status"],"held")

    def test_no_new_date_or_unverified_announcement(self):
        for data in (CSV.replace(b"2027-05-01",b"01/05"),
                     CHANGE.replace(b"2027-06-01",b"")):
            self.assertEqual(self.put(self.source(mail(data)),mode="changes")["status"],"held")
        self.assertEqual(self.rows(),[])


if __name__=="__main__":
    unittest.main()
