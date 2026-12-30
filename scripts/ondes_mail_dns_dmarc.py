"""Offline DNS evidence contract and exact-domain DMARC rehearsal.

Not a DNSSEC validator or full RFC 9989 implementation. No real DNS,
network, mailbox or authorization. The fixture snapshot is authenticated
out of band by the test caller, never by a header or a DNS AD flag alone.
"""
import base64
import datetime as dt
import hmac
import json
import re

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as organizers
from scripts import ondes_mail_provenance as provenance
from scripts import ondes_mail_dkim as dkim

SCHEMA="ondes.mail.dns.fixture.v1"
MAX_TTL=3600
MAX_SNAPSHOT_BYTES=128*1024
MAX_RECORDS=8
MAX_TXT=4096
MAX_CHUNKS=32
MAX_FUTURE=5
SECURITY={"secure","insecure","bogus","indeterminate"}
OUTCOMES={"answer","nxdomain","nodata","temporary_error"}
FIELDS={"schema","app","messageFingerprint","capturedAt","answers"}
ANSWER_FIELDS={"name","type","outcome","security","ttl","records"}
POLICIES={"none","quarantine","reject"}
HEX=re.compile(r"[0-9a-f]{64}")


class Held(ValueError):
    pass


def require(ok,reason):
    if not ok:
        raise Held(reason)


def decode_record(chunks):
    require(type(chunks) is list and 0<len(chunks)<=MAX_CHUNKS,"dns_record_held")
    output=bytearray()
    for chunk in chunks:
        require(type(chunk) is str and 0<len(chunk)<=344 and chunk.isascii(),"dns_record_held")
        try:
            raw=base64.b64decode(chunk,validate=True)
        except ValueError:
            raise Held("dns_record_held") from None
        require(0<len(raw)<=255 and base64.b64encode(raw).decode()==chunk,"dns_record_held")
        output.extend(raw)
        require(len(output)<=MAX_TXT,"dns_record_held")
    return bytes(output)


def answer(value,expected):
    require(type(value) is dict and set(value)==ANSWER_FIELDS and value["name"]==expected
            and value["type"]=="TXT" and value["outcome"] in OUTCOMES
            and value["security"] in SECURITY,"dns_binding_held")
    require(type(value["ttl"]) is int and 0<value["ttl"]<=2147483647,"dns_ttl_held")
    records=value["records"]
    require(type(records) is list and len(records)<=MAX_RECORDS,"dns_record_held")
    require((value["outcome"]=="answer")==bool(records),"dns_record_held")
    return [decode_record(chunks) for chunks in records]


def policy_record(records):
    # Narrow initial profile: direct record, explicit valid p, exact
    # DMARC1 version tag first. No tree walk or reporting destinations.
    candidates=[]
    for raw in records:
        try:
            text=raw.decode("ascii")
        except UnicodeError:
            continue
        if re.match(r"^\s*v\s*=\s*DMARC1(?:\s*;|\s*$)",text):
            candidates.append(text)
    require(len(candidates)==1,"dmarc_policy_ambiguous_or_missing")
    try:
        fields=dkim.tags(candidates[0])
    except ValueError:
        raise Held("dmarc_policy_held") from None
    require(fields.get("v")=="DMARC1" and fields.get("p") in POLICIES
            and fields.get("adkim","r") in {"r","s"}
            and fields.get("aspf","r") in {"r","s"}
            and all(fields.get(k,"none") in POLICIES for k in ("sp","np"))
            and fields.get("t","n") in {"n","y"} and fields.get("psd","u") in {"y","n","u"},
            "dmarc_policy_held")
    # We do not apply delivery/disposition rules, interpret reporting
    # URIs, or infer authority from a policy such as p=reject.
    return fields["p"]


def evaluate(raw,app,key,*,now,snapshot,verify_fixture_snapshot):
    base={"status":"held","reason":None,"dnsFixtureAccepted":False,
          "dkimCryptographicFixturePassed":False,"directPolicyFound":False,
          "strictDmarcFixturePassed":False,"policy":None,
          "senderAuthenticated":False,"publicUseVerified":False,
          "publicationAllowed":False,"spfVerified":False,"dmarcVerified":False,
          "simulationOnly":True}
    try:
        require(app in collector.ACCOUNTS and isinstance(key,bytes) and len(key)>=32,
                "dns_binding_held")
        require(type(snapshot) is dict,"dns_binding_held")
        encoded=organizers.canonical(snapshot)
        require(0<len(encoded)<=MAX_SNAPSHOT_BYTES,"dns_binding_held")
        snapshot=json.loads(encoded)
        domain,query=dkim.inspect(raw)
        names={query.decode("ascii"),"_dmarc."+domain+"."}
        now=provenance.now_utc(now)
        require(type(snapshot) is dict and set(snapshot)==FIELDS and snapshot["schema"]==SCHEMA
                and snapshot["app"]==app and type(snapshot["messageFingerprint"]) is str
                and HEX.fullmatch(snapshot["messageFingerprint"])
                and hmac.compare_digest(snapshot["messageFingerprint"],
                    collector.fingerprint(key,app,b"message",raw)),"dns_binding_held")
        captured=provenance.timestamp(snapshot["capturedAt"])
        age=(now-captured).total_seconds()
        require(0<=age<=MAX_TTL,"dns_stale")
        answers=snapshot["answers"]
        require(type(answers) is dict and set(answers)==names,"dns_binding_held")
        decoded={name:answer(answers[name],name) for name in sorted(names)}
        require(callable(verify_fixture_snapshot) and
                verify_fixture_snapshot(organizers.canonical(snapshot)) is True,
                "dns_snapshot_untrusted")
        base["dnsFixtureAccepted"]=True
        for name in sorted(names):
            value=answers[name]
            require(age<min(value["ttl"],MAX_TTL),"dns_stale")
            require(value["outcome"]!="temporary_error","dns_temporary_error")
            require(value["security"]=="secure","dns_security_held")
        require(answers[query.decode()]["outcome"]=="answer","dkim_key_missing")
        require(answers["_dmarc."+domain+"."]["outcome"]=="answer",
                "dmarc_direct_policy_missing")
        records=decoded[query.decode()]
        require(len(records)==1,"dkim_key_ambiguous")
        p=policy_record(decoded["_dmarc."+domain+"."])
        base.update(directPolicyFound=True,policy=p)
        # Recompute the cryptographic check on these exact bytes and
        # this exact key, not on caller-provided DKIM pass flags.
        checked=dkim.verify_fixture(raw,{query:records[0]})
        require(checked["status"]=="fixture_cryptographic_pass"
                and checked["cryptographicDkimPassed"] is True
                and checked["strictDomainAlignmentVerified"] is True
                and checked["canonicalizedFullBodyVerified"] is True,
                "dkim_not_verified")
        return {**base,"status":"fixture_pass","dkimCryptographicFixturePassed":True,
                "strictDmarcFixturePassed":True}
    except Held as exc:
        return {**base,"reason":str(exc)}
    except dkim.Held:
        return {**base,"reason":"dkim_profile_held"}
    except Exception:
        return {**base,"reason":"dns_dmarc_held"}
