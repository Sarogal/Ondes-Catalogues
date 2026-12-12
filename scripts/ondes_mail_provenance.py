"""Offline provenance policy, NOT an SPF/DKIM/DMARC verifier.

The only accepted attestation channel is an explicitly supplied independent
verifier. No real verifier is implemented or configured. Simulated evidence
never sets senderAuthenticated or authorizes publication.
"""
import datetime as dt
import email.policy
from email.parser import BytesParser
import hmac
import json
import re

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as organizers

SCHEMA="ondes.mail.receipt.attestation.v1"
MAX_AGE=dt.timedelta(hours=24)
MAX_ATTESTATION_BYTES=8192
MAX_FUTURE=dt.timedelta(minutes=5)
RESULTS={"pass","fail","none","neutral","softfail","temperror","permerror"}
FIELDS={"schema","app","messageFingerprint","fromAddress","checkedAt",
        "spf","spfDomain","dkim","dkimDomain","dmarc","dmarcDomain",
        "fullBodyVerified","fromHeaderVerified"}
HEX=re.compile(r"[0-9a-f]{64}")


def now_utc(value):
    if not isinstance(value,dt.datetime) or value.tzinfo is None:
        raise ValueError("invalid_clock")
    return value.astimezone(dt.timezone.utc)


def timestamp(value):
    if not isinstance(value,str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z",value):
        raise ValueError("invalid_timestamp")
    return dt.datetime.strptime(value,"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)


def evaluate(raw,app,key,db,*,now,attestation=None,verify_attestation=None):
    """Simulate an independently attested receipt bound to exact raw bytes.

    verify_attestation must be trusted code supplied out of band, not a
    function or input selected by mail. No built-in provider trust, no
    parsing of Authentication-Results/Received-SPF/ARC for authority.
    Never pass a fixture verifier or unsigned assertion into production.
    """
    base={"provenanceStatus":"held","reason":None,"identityLevel":0,
          "organizationId":None,"simulatedPolicyPassed":False,
          "senderAuthenticated":False,"publicUseVerified":False,
          "publicationAllowed":False,"simulationOnly":True}
    def held(reason,level=0):
        return {**base,"reason":reason,"identityLevel":level}
    try:
        if (app not in collector.ACCOUNTS or not isinstance(key,bytes) or len(key)<32
                or not isinstance(raw,bytes) or not 0<len(raw)<=collector.MAX_BYTES):
            return held("invalid_binding")
        now=now_utc(now)
        message=BytesParser(policy=email.policy.default).parsebytes(raw)
        headers=message.get_all("From",[])
        if (len(headers)!=1 or message.defects or getattr(headers[0],"defects",())
                or len(getattr(headers[0],"addresses",()))!=1
                or any(group.display_name is not None for group in headers[0].groups)):
            return held("ambiguous_from")
        sender=organizers.address(headers[0].addresses[0].addr_spec)
        domain=sender.rsplit("@",1)[1]
        identity=organizers.lookup(db,app,key,sender)
        if identity["identityStatus"]!="identified":
            return held({"revoked":"organizer_revoked","candidate":"organizer_unverified",
                         "registry_held":"registry_held"}.get(identity["identityStatus"],
                                                            "organizer_unknown"))
        if attestation is None or verify_attestation is None:
            return held("trusted_receipt_unavailable",1)
        if type(attestation) is not dict or set(attestation)!=FIELDS:
            return held("attestation_invalid",1)
        encoded=organizers.canonical(attestation)
        if not 0<len(encoded)<=MAX_ATTESTATION_BYTES:
            return held("attestation_invalid",1)
        attestation=json.loads(encoded)
        # Exact byte binding, application and normalized From address.
        digest=collector.fingerprint(key,app,b"message",raw)
        if (attestation["schema"]!=SCHEMA or attestation["app"]!=app
                or attestation["fromAddress"]!=sender
                or not isinstance(attestation["messageFingerprint"],str)
                or not HEX.fullmatch(attestation["messageFingerprint"])
                or not hmac.compare_digest(attestation["messageFingerprint"],digest)):
            return held("attestation_binding_mismatch",1)
        checked=timestamp(attestation["checkedAt"])
        if checked>now+MAX_FUTURE or now-checked>MAX_AGE:
            return held("attestation_expired",1)
        for method in ("spf","dkim","dmarc"):
            if attestation[method] not in RESULTS:
                return held("attestation_invalid",1)
            value=attestation[method+"Domain"]
            if value is not None:
                organizers.host(value)
        if (type(attestation["fullBodyVerified"]) is not bool
                or type(attestation["fromHeaderVerified"]) is not bool):
            return held("attestation_invalid",1)
        # The trusted verifier must authenticate the whole canonical
        # attestation, including all outcomes, exact fingerprint and time.
        if verify_attestation(organizers.canonical(attestation)) is not True:
            return held("attestation_untrusted",1)
        # Conservative strict alignment, plus verified full message body.
        # SPF alone is not a content signature; relaxed alignment deliberately
        # remains held pending a separate policy review.
        if (attestation["dkim"]!="pass" or attestation["dkimDomain"]!=domain
                or attestation["dmarc"]!="pass" or attestation["dmarcDomain"]!=domain
                or not attestation["fullBodyVerified"] or not attestation["fromHeaderVerified"]):
            return held("authentication_or_alignment_insufficient",1)
        return {**base,"provenanceStatus":"simulated_pass","identityLevel":1,
                "organizationId":identity["organizationId"],"simulatedPolicyPassed":True}
    except Exception:
        return held("provenance_held")
