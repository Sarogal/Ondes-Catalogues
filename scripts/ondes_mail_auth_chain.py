"""Combined independent DNS/DKIM and receipt provenance fixture gate.

A pass is solely a synthetic chain-of-evidence result. No production
attestor, mailbox, DNS resolver, sender authentication or event authority.
Both external fixture callbacks must be supplied by trusted test code.
"""
import email.policy
from email.parser import BytesParser
import json

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_dkim as dkim
from scripts import ondes_mail_dns_dmarc as dns
from scripts import ondes_mail_organizers as organizers
from scripts import ondes_mail_provenance as provenance

MAX_SNAPSHOT=128*1024
MAX_RECEIPT=8192


def frozen(value,limit):
    """Use only the canonical pre-callback copy, never mutable caller data."""
    if type(value) is not dict:
        raise ValueError("evidence_held")
    encoded=organizers.canonical(value)
    if not 0<len(encoded)<=limit:
        raise ValueError("evidence_held")
    return json.loads(encoded)


def evaluate(raw,app,key,db,*,now,snapshot,verify_fixture_snapshot,
             attestation,verify_attestation):
    base={"status":"held","reason":None,"receiptPolicyPassed":False,
          "dnsDkimPolicyPassed":False,"organizerRechecked":False,
          "combinedFixturePassed":False,"senderAuthenticated":False,
          "publicUseVerified":False,"publicationAllowed":False,
          "dmarcVerified":False,"spfVerified":False,"simulationOnly":True}
    def held(reason):
        return {**base,"reason":reason}
    try:
        if (app not in collector.ACCOUNTS or type(key) is not bytes or len(key)<32
                or not callable(verify_fixture_snapshot) or not callable(verify_attestation)):
            return held("invalid_context")
        domain,_=dkim.inspect(raw)
        now=provenance.now_utc(now)
        receipt=frozen(attestation,MAX_RECEIPT)
        evidence=frozen(snapshot,MAX_SNAPSHOT)
        # Check receipt identity and its independent signature before
        # performing cryptography on any DNS-provided key.
        first=provenance.evaluate(raw,app,key,db,now=now,attestation=receipt,
                                  verify_attestation=verify_attestation)
        if first["simulatedPolicyPassed"] is not True:
            return held("receipt_policy_held")
        base["receiptPolicyPassed"]=True
        oid=first["organizationId"]
        captured=provenance.timestamp(evidence["capturedAt"])
        checked=provenance.timestamp(receipt["checkedAt"])
        # A receipt cannot attest a DNS observation captured after it.
        # Neither future-dated receipts nor expired DNS evidence qualify.
        if not captured<=checked<=now:
            return held("evidence_time_binding_held")
        checked_dns=dns.evaluate(raw,app,key,now=now,snapshot=evidence,
                                 verify_fixture_snapshot=verify_fixture_snapshot)
        if not (checked_dns["status"]=="fixture_pass"
                and checked_dns["dnsFixtureAccepted"] is True
                and checked_dns["dkimCryptographicFixturePassed"] is True
                and checked_dns["strictDmarcFixturePassed"] is True
                and checked_dns["directPolicyFound"] is True):
            return held("dns_dkim_policy_held")
        base["dnsDkimPolicyPassed"]=True
        message=BytesParser(policy=email.policy.default).parsebytes(raw)
        sender=organizers.address(message["From"].addresses[0].addr_spec)
        if sender!=receipt["fromAddress"] or sender.rsplit("@",1)[1]!=domain:
            return held("receipt_binding_held")
        # A registry revocation during DNS/crypto must cancel the result.
        identity=organizers.lookup(db,app,key,sender)
        if not (identity["identityStatus"]=="identified" and
                identity["organizationId"]==oid and identity["identityLevel"]==1):
            return held("organizer_changed")
        base["organizerRechecked"]=True
        return {**base,"status":"fixture_pass","combinedFixturePassed":True}
    except Exception:
        return held("combined_evidence_held")
