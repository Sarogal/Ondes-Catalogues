"""Bounded rotating spreadsheet fixture sweep, no real mail or scheduler.

Explicit setup on a disposable account-bound state. Selection and sealed
qualification share the local lock. Commit cursor only after the whole
page succeeds; previously committed proofs are idempotent on retry.
Quarantines remain unchanged. No receipt authentication or catalogue writes.
"""
import datetime as dt
import hmac
import json

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_fixture_cycle as fixture
from scripts import ondes_mail_bridge_common as gate
from scripts import ondes_mail_lifecycle as lifecycle
from scripts import ondes_mail_organizers as organizers
from scripts import ondes_mail_referrals as refs
from scripts import ondes_mail_referral_consumer as consumer
from scripts import ondes_mail_spreadsheet_admission as admission
from scripts import ondes_mail_spreadsheet_cycle as cycle
from scripts import ondes_mail_spreadsheet_proofs as proof

SCHEMA="ondes.mail.spreadsheet.sweep.fixture.v1"


def initial(app,epoch=0):
    return {"schema":SCHEMA,"app":app,"epoch":epoch,"afterUid":0}


def encode(app,key,value):
    raw=organizers.canonical(value)
    return raw,collector.fingerprint(key,app,b"fixture-spreadsheet-sweep",raw)


def load(db,app,key):
    organizers.binding(db,app,key)
    rows=db.execute("SELECT payload,tag FROM fixture_spreadsheet_sweep").fetchall()
    gate.require(len(rows)==1,"spreadsheet_sweep_integrity")
    raw,tag=rows[0]
    gate.require(type(raw) is bytes and 0<len(raw)<=1024 and type(tag) is str and
                 hmac.compare_digest(tag,collector.fingerprint(key,app,
                    b"fixture-spreadsheet-sweep",raw)),"spreadsheet_sweep_integrity")
    value=json.loads(raw)
    gate.require(type(value) is dict and set(value)==set(initial(app)) and
                 value["schema"]==SCHEMA and value["app"]==app and
                 organizers.canonical(value)==raw and
                 all(type(value[k]) is int and 0<=value[k]<=collector.MAX_UID
                     for k in ("epoch","afterUid")) and
                 (value["epoch"]>0 or value["afterUid"]==0),
                 "spreadsheet_sweep_integrity")
    return (raw,tag),value


def initialize(db,app,key):
    proof.initialize(db,app,key)
    try:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS fixture_spreadsheet_sweep "
                   "(id INTEGER PRIMARY KEY CHECK(id=1), payload BLOB NOT NULL, tag TEXT NOT NULL)")
        db.execute("INSERT OR IGNORE INTO fixture_spreadsheet_sweep VALUES (1,?,?)",
                   encode(app,key,initial(app)))
        load(db,app,key)
        db.commit()
    except Exception:
        db.rollback()
        raise gate.Held("spreadsheet_sweep_setup_held") from None


def checkpoint(db,app,key,source,*,expected,value,current,after_uid,rows):
    try:
        db.execute("BEGIN IMMEDIATE")
        actual,_=load(db,app,key)
        epoch=value["epoch"]
        gate.require(actual==expected and epoch==source.uidvalidity and
                     epoch==lifecycle.bound(db,app,key,current) and
                     admission.pending(db,epoch,current,after_uid)==rows,
                     "spreadsheet_sweep_changed")
        for uid,digest in rows:
            raw=source.read(uid)
            gate.require(type(raw) is bytes and hmac.compare_digest(
                         digest,collector.fingerprint(key,app,b"message",raw)),
                         "spreadsheet_sweep_changed")
        db.execute("UPDATE fixture_spreadsheet_sweep SET payload=?,tag=? WHERE id=1",
                   encode(app,key,value))
        load(db,app,key)
        db.commit()
    except Exception:
        db.rollback()
        raise gate.Held("spreadsheet_sweep_checkpoint_held") from None


def run(state_path,app,key,*,epoch,messages,now,today,snapshots):
    report={"schema":SCHEMA,"status":"held","stage":"setup","selection":None,
            "qualification":None,"checkpointCommitted":False,"wrapped":False,
            "simulationOnly":True,"receiptVerified":False,"senderAuthenticated":False,
            "publicationAllowed":False,"mutationAllowed":False,"productionWrites":0,
            "catalogueWrites":0,"publisherCalls":0}
    try:
        gate.require(app in refs.ROUTES and type(today) is dt.date and
                     type(snapshots) is dict,"invalid_context")
        source=fixture.FixtureSource(epoch,messages)
        current=refs.clock(now)
        with collector.cycle_lock(state_path):
            db=collector.open_state(state_path,app,key)
            try:
                fixture.preflight(db,app,key,now)
                consumer.context(app,snapshots,today)
                expected,value=load(db,app,key)
                gate.require(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                     "AND name='fixture_spreadsheet_proofs'").fetchone() is not None,
                     "spreadsheet_setup_required")
                gate.require(epoch==lifecycle.bound(db,app,key,current),"receipt_unavailable")
                if value["epoch"]!=epoch:
                    value=initial(app,epoch)
                after=value["afterUid"]
                rows=admission.pending(db,epoch,current,after)
                report["stage"]="selection"
                jobs,counts,next_uid=admission.plan_locked(db,app,key,source,now=now,
                                                          after_uid=after)
                report["selection"]=counts
                gate.require(admission.pending(db,epoch,current,after)==rows,
                             "spreadsheet_sweep_changed")
                if jobs:
                    cycle.plan_checked(jobs,source)
                    report["stage"]="qualification"
                    result={"stage":"setup","jobsPlanned":len(jobs),"jobsCompleted":0,
                            "newBatches":0,"duplicateBatches":0,"refreshedBatches":0,"verifiedFields":0,
                            "diagnosed":0,"changesReviewed":0,
                            "diagnosedByMotor":{r:0 for r in sorted(refs.ROUTES[app].values())},
                            "workerConcordanceVerified":False}
                    report["qualification"]=result
                    completed=cycle.qualify_locked(db,app,key,source,jobs=jobs,now=now,
                                      today=today,snapshots=snapshots,result=result,receipt_refresh=True)
                    gate.require(completed["status"]=="simulated" and
                                 completed["jobsCompleted"]==len(jobs),
                                 "spreadsheet_sweep_qualification_held")
                    report["qualification"]=completed
                report["stage"]="checkpoint"
                value={**value,"afterUid":next_uid or 0}
                checkpoint(db,app,key,source,expected=expected,value=value,current=current,
                           after_uid=after,rows=rows)
                return {**report,"status":"simulated","stage":"complete",
                        "checkpointCommitted":True,"wrapped":next_uid is None}
            finally:
                db.close()
    except Exception:
        return {**report,"status":"partial" if report["selection"] is not None else "held"}
