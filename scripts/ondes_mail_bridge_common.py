"""Common read-only gate for the two synthetic mail referral bridges."""
import email.policy
from email.parser import BytesParser

from scripts import ondes_mail_event_blocks as blocks
from scripts import ondes_mail_mime_pipeline as pipeline
from scripts import ondes_mail_provenance as provenance


class Held(ValueError):
    pass


def require(ok,reason="bridge_held"):
    if not ok:
        raise Held(reason)


def parse_bound(raw,app,key,db,*,now,attestation,verify_attestation):
    decision=provenance.evaluate(raw,app,key,db,now=now,attestation=attestation,
                                 verify_attestation=verify_attestation)
    require(decision["simulatedPolicyPassed"] is True,"provenance_held")
    message=BytesParser(policy=email.policy.default).parsebytes(raw)
    leaves=pipeline.parts(message)
    require(len(leaves)==1 and not pipeline.attached(leaves[0])
            and leaves[0].get_content_type()=="text/plain","plain_block_required")
    report=pipeline.analyze(raw,app,key)
    require(report["classification"]=="private_review" and report["structuredCandidates"]>0,
            "message_held")
    parsed=pipeline.structured_text(leaves[0].get_content(),app,allow_sentences=True)
    require(parsed["classification"]=="structured_research"
            and len(parsed["events"])==report["structuredCandidates"],"message_held")
    return parsed["events"],decision["organizationId"]


def recheck(db,app,key,attestation,oid):
    state=provenance.organizers.lookup(db,app,key,attestation["fromAddress"])
    require(state["identityStatus"]=="identified" and
            state["organizationId"]==oid,"provenance_held")
