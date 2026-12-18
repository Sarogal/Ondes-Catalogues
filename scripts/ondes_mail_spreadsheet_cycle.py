"""Explicit bounded spreadsheet-to-catalogue fixture cycle.

No collector admission override, mailbox receipt, real mail or Publisher.
Caller supplies only synthetic messages, explicit UID/purpose plan and
fixture catalogue snapshots. The same state lock protects all stages.
A failed stage never reports completion. Proof commits are idempotent.
"""
import datetime as dt

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_fixture_cycle as fixture
from scripts import ondes_mail_bridge_common as gate
from scripts import ondes_mail_spreadsheet_proofs as proof
from scripts import ondes_mail_spreadsheet_qualification as qualification
from scripts import ondes_mail_referral_consumer as consumer
from scripts import ondes_mail_referrals as refs

MAX_JOBS=5


def plan_checked(jobs,source):
    gate.require(type(jobs) is tuple and 0<len(jobs)<=MAX_JOBS,"invalid_plan")
    seen=set()
    for item in jobs:
        gate.require(type(item) is tuple and len(item)==2,"invalid_plan")
        uid,mode=item
        gate.require(type(uid) is int and 0<uid<source.uidnext and
                     type(mode) is str and mode in proof.READERS and
                     uid not in seen,"invalid_plan")
        seen.add(uid)
        # Exact envelope is checked before any proof write or worker launch.
        proof.attachment(source.read(uid))
    return jobs


def run(state_path,app,key,*,epoch,messages,jobs,now,today,snapshots):
    routes={r:0 for r in sorted(refs.ROUTES.get(app,{}).values())}
    base={"schema":"ondes.mail.spreadsheet.fixture-cycle.v1",
          "status":"held","stage":"setup","jobsPlanned":0,"jobsCompleted":0,
          "newBatches":0,"duplicateBatches":0,"refreshedBatches":0,"verifiedFields":0,
          "diagnosed":0,"changesReviewed":0,"diagnosedByMotor":routes,
          "workerConcordanceVerified":False,"catalogueWrites":0,"publisherCalls":0,
          "receiptVerified":False,"senderAuthenticated":False,
          "independentEventVerificationRequired":True,"simulationOnly":True,
          "publicationAllowed":False,"mutationAllowed":False,"productionWrites":0}
    result=dict(base)
    try:
        gate.require(type(today) is dt.date and type(snapshots) is dict and
                     app in refs.ROUTES,"invalid_context")
        source=fixture.FixtureSource(epoch,messages)
        jobs=plan_checked(jobs,source)
        result["jobsPlanned"]=len(jobs)
        with collector.cycle_lock(state_path):
            db=collector.open_state(state_path,app,key)
            try:
                fixture.preflight(db,app,key,now)
                consumer.context(app,snapshots,today)
                gate.require(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                                        "AND name='fixture_spreadsheet_proofs'").fetchone()
                             is not None,"spreadsheet_setup_required")
                return qualify_locked(db,app,key,source,jobs=jobs,now=now,
                                      today=today,snapshots=snapshots,result=result)
            finally:
                db.close()
    except Exception:
        # Counts of earlier committed work are not a complete batch.
        return {**result,"status":"partial" if result["stage"]!="setup" else "held"}


def qualify_locked(db,app,key,source,*,jobs,now,today,snapshots,result,receipt_refresh=False):
    """Internal shared stage; caller owns the per-state lock and preflight."""
    for uid,mode in jobs:
        result["stage"]="record"
        recorded=proof.record(db,app,key,source,uid=uid,mode=mode,
                              now=now,worker_bound=True,receipt_refresh=receipt_refresh)
        gate.require(recorded["status"]=="simulated" and
                     recorded["workerConcordanceVerified"] is True,
                     "spreadsheet_record_held")
        for field in ("newBatches","duplicateBatches","refreshedBatches"):
            result[field]+=recorded[field]
        result["stage"]="replay"
        replayed=proof.replay(db,app,key,source,uid=uid,mode=mode,
                              now=now,worker_bound=True)
        gate.require(replayed["status"]=="simulated" and
                     replayed["workerConcordanceVerified"] is True,
                     "spreadsheet_replay_held")
        result["stage"]="qualification"
        preview=qualification.preview(db,app,key,source,uid=uid,mode=mode,
                      now=now,today=today,snapshots=snapshots,worker_bound=True)
        gate.require(preview["status"]=="simulated" and
                     preview["workerConcordanceVerified"] is True and
                     preview["catalogueWrites"]==preview["publisherCalls"]==0 and
                     preview["publicationAllowed"] is False and
                     preview["mutationAllowed"] is False,
                     "spreadsheet_qualification_held")
        result["verifiedFields"]+=replayed["verifiedFields"]
        for field in ("diagnosed","changesReviewed"):
            result[field]+=preview[field]
        for route,count in preview["diagnosedByMotor"].items():
            result["diagnosedByMotor"][route]+=count
        result["jobsCompleted"]+=1
    return {**result,"status":"simulated","stage":"complete",
            "workerConcordanceVerified":True}
