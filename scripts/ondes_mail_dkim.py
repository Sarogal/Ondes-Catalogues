"""Independent DKIM cryptographic rehearsal with synthetic DNS only.

No SMTP/IMAP/network or production authentication. A cryptographic pass
does not establish mailbox-level identity, SPF/DMARC, permission to
redistribute, or event truth. dkimpy is optional until the dedicated
native dependency preflight has passed. No fallback verifier.
"""
import base64
import email.policy
from email.parser import BytesParser
import importlib.metadata
import logging
import re

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as organizers

VERSION="1.1.8"
MAX_HEADERS=100
MAX_HEADER_BYTES=32768
MAX_TAG_BYTES=8192
MAX_DNS_RECORD=4096
MIN_KEY_BITS=2048
LABEL=re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
TAG=re.compile(r"[a-z][a-z0-9_]*")
REQUIRED={"v","a","b","bh","d","h","s"}
SIGNED_INTERPRETATION={"from","subject","date","message-id","mime-version",
                       "content-type","content-transfer-encoding",
                       "content-disposition","content-id","content-description",
                       "sender","reply-to"}
ALGORITHMS={"rsa-sha256"}
BASE64=re.compile(r"[A-Za-z0-9+/]+={0,2}")


class Held(ValueError):
    pass


def require(ok,reason="dkim_policy_held"):
    if not ok:
        raise Held(reason)


def tags(value):
    """Narrow ASCII tag-list parser for policy checks; not DKIM verification."""
    require(isinstance(value,str) and value.isascii() and len(value)<=MAX_TAG_BYTES,
            "dkim_tags_held")
    value=re.sub(r"\r\n[ \t]+"," ",value)
    require(not any(ord(c)<32 and c!="\t" for c in value),"dkim_tags_held")
    result={}
    entries=value.strip().split(";")
    if entries[-1].strip()=="":
        entries.pop()
    for entry in entries:
        name,sep,field=entry.partition("=")
        name=name.strip()
        require(sep=="=" and bool(TAG.fullmatch(name)) and name not in result,
                "dkim_tags_held")
        result[name]=field.strip()
    return result


def decode_b64(value):
    flat=re.sub(r"[ \t]","",value)
    require(bool(BASE64.fullmatch(flat)),"dkim_tags_held")
    try:
        return base64.b64decode(flat,validate=True)
    except ValueError:
        raise Held("dkim_tags_held") from None


def inspect(raw):
    """Return only transient verification inputs for a narrow fixture profile."""
    require(type(raw) is bytes and 0<len(raw)<=collector.MAX_BYTES,"message_held")
    # Reject ambiguous transport normalization. Verify received octets, not
    # a reserialized EmailMessage. CRLF is required for this first profile.
    head,sep,body=raw.partition(b"\r\n\r\n")
    require(bool(sep) and len(head)<=MAX_HEADER_BYTES and body.endswith(b"\r\n")
            and b"\x00" not in raw and not re.search(rb"(?<!\r)\n|\r(?!\n)",raw),
            "message_held")
    require(all(len(line)<=998 for line in raw.split(b"\r\n")),"message_held")
    message=BytesParser(policy=email.policy.default).parsebytes(raw)
    require(not message.defects and len(message.keys())<=MAX_HEADERS,"message_held")
    from_headers=message.get_all("From",[])
    require(len(from_headers)==1 and not from_headers[0].defects
            and len(from_headers[0].addresses)==1
            and all(group.display_name is None for group in from_headers[0].groups),
            "from_held")
    sender=organizers.address(from_headers[0].addresses[0].addr_spec)
    domain=sender.rsplit("@",1)[1]
    require(domain.endswith(".invalid"),"fixture_domain_required")
    # Compare raw header values, not the email library's decoded rendering.
    headers=[(name.lower(),value) for name,value in message.raw_items()]
    signatures=[value for name,value in headers if name=="dkim-signature"]
    # Multiple signatures are common in production, deliberately held for
    # this restricted initial profile to avoid selecting the wrong one.
    require(len(signatures)==1,"signature_count_held")
    fields=tags(signatures[0])
    require(REQUIRED<=set(fields) and fields["v"]=="1"
            and fields["a"] in ALGORITHMS and "l" not in fields,"signature_policy_held")
    require(fields["d"]==domain,"alignment_held")
    selector=fields["s"]
    require(bool(LABEL.fullmatch(selector)),"selector_held")
    require(fields.get("q","dns/txt")=="dns/txt","signature_policy_held")
    # Simple body canonicalization is a provisional narrow choice.
    # Both canonicalizations permit trailing empty lines; this is not
    # an assertion that literally every raw byte is signed.
    require(fields.get("c","simple/simple") in {"simple/simple","relaxed/simple"},
            "canonicalization_held")
    # Optional AUID must not name another domain or mailbox.
    require(fields.get("i","@"+domain) in {"@"+domain,sender},"identity_held")
    names=[name.strip().lower() for name in fields["h"].split(":")]
    require(len(names)<=MAX_HEADERS and all(re.fullmatch(r"[a-z0-9-]+",name)
            for name in names),"signed_headers_held")
    for name in SIGNED_INTERPRETATION:
        occurrences=sum(header==name for header,_ in headers)
        require(occurrences<=1 and (occurrences==0 or name in names),"signed_headers_held")
    require({"from","subject","date"}<=set(names)
            and all(sum(header==name for header,_ in headers)==1
                    for name in ("from","subject","date")),"signed_headers_held")
    require(len(decode_b64(fields["bh"]))==32
            and 256<=len(decode_b64(fields["b"]))<=512,"signature_policy_held")
    return domain,(selector+"._domainkey."+domain+".").encode("ascii")


def key_record(record):
    require(type(record) is bytes and 0<len(record)<=MAX_DNS_RECORD,"key_held")
    try:
        fields=tags(record.decode("ascii"))
    except UnicodeError:
        raise Held("key_held") from None
    require(fields.get("v","DKIM1")=="DKIM1" and fields.get("k","rsa")=="rsa"
            and bool(fields.get("p")),"key_held")
    require(fields.get("h","sha256")=="sha256"
            and fields.get("s","*") in {"*","email"} and "t" not in fields,
            "key_held")
    decode_b64(fields["p"])
    return record


def library():
    """No silent substitution or automatic installation."""
    if importlib.metadata.version("dkimpy")!=VERSION:
        raise Held("dkim_dependency_unavailable")
    import dkim
    return dkim


def verify_fixture(raw,dns_records):
    """Real library verification if available, with an in-memory DNS fixture.

    dns_records is trusted test input, NOT parsed from the email. Only one
    exact .invalid lookup is permitted. No DMARC pass is inferred from DKIM.
    All results remain non-authoritative; no production integration.
    """
    base={"status":"held","reason":None,"cryptographicDkimPassed":False,
          "strictDomainAlignmentVerified":False,"canonicalizedFullBodyVerified":False,
          "senderAuthenticated":False,"publicUseVerified":False,
          "publicationAllowed":False,"dmarcVerified":False,"spfVerified":False,
          "simulationOnly":True}
    try:
        _,name=inspect(raw)
        require(type(dns_records) is dict and set(dns_records)=={name},"fixture_dns_held")
        record=key_record(dns_records[name])
        try:
            dkim=library()
        except (ImportError,importlib.metadata.PackageNotFoundError):
            raise Held("dkim_dependency_unavailable") from None
        calls=0
        def dnsfunc(query,timeout=5):
            nonlocal calls
            calls+=1
            require(calls==1 and query==name,"fixture_dns_held")
            return record
        logger=logging.Logger("ondes-dkim-fixture")
        logger.addHandler(logging.NullHandler())
        logger.propagate=False
        verifier=dkim.DKIM(raw,logger=logger,minkey=MIN_KEY_BITS,timeout=5)
        require(verifier.verify(idx=0,dnsfunc=dnsfunc) is True and calls==1,
                "signature_verification_failed")
        return {**base,"status":"fixture_cryptographic_pass",
                "cryptographicDkimPassed":True,"strictDomainAlignmentVerified":True,
                "canonicalizedFullBodyVerified":True}
    except Held as exc:
        return {**base,"reason":str(exc)}
    except Exception:
        return {**base,"reason":"dkim_verification_held"}
