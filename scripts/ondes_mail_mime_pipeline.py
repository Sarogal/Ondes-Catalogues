"""Synthetic-only MIME orchestration. Not called by IMAP or Publishers.

Analyze all supported attachments before exposing aggregate research hints.
No raw content, filenames, sender, links, event names or calendar UIDs in
the returned report. Deduplication is exact and local to this message.
"""
import base64
import binascii
import email.policy
from email.parser import BytesParser
import hashlib
import quopri
import re

from scripts import ondes_mail_content as content
from scripts import ondes_mail_documents as documents
from scripts import ondes_mail_calendar as calendar
from scripts import ondes_mail_event_blocks as blocks
from scripts import ondes_mail_announcement_sentences as sentences
from scripts import ondes_mail_tour_tables as tours
from scripts import ondes_mail_festival_daily as daily
from scripts import ondes_mail_html_tables as html_tables

MAX_BYTES=512_000
MAX_ATTACHMENTS=4
MAX_DECODED_BYTES=384_000
MAX_DEPTH=12
FLAGS={"publicationAllowed":False,"publicUseVerified":False,
       "senderAuthenticated":False,"simulationOnly":True}
REASONS={"restricted_notice","child_privacy_risk","event_change_unverified",
         "conversation_thread","unsupported_attachment","unsupported_mime",
         "nested_message","mime_limit","malformed_mime","content_limit",
         "content_limit_or_malformed","malformed_text","document_signature_or_size",
         "document_worker_held","document_text_unavailable","unsupported_document",
         "calendar_size","calendar_encoding","calendar_limit","calendar_malformed",
         "calendar_parameters","calendar_timezone","calendar_date_order",
         "calendar_duration","calendar_binding","calendar_component",
         "calendar_duplicate_uid","calendar_header","calendar_recurrence",
         "calendar_private_fields","calendar_active_fields","calendar_field",
         "personal_contact_risk"}


class Held(ValueError):
    pass


def require(ok,reason):
    if not ok:
        raise Held(reason)


def parts(message):
    """Bound traversal without trusting recursive MIME nesting."""
    stack=[(message,0)]
    count=0
    leaves=[]
    while stack:
        part,depth=stack.pop()
        count+=1
        require(count<=content.MAX_PARTS and depth<=MAX_DEPTH,"mime_limit")
        require(not part.defects,"malformed_mime")
        for field in ("Content-Type","Content-Disposition","Content-Transfer-Encoding"):
            headers=part.get_all(field,[])
            require(len(headers)<=1 and not any(getattr(h,"defects",()) for h in headers),
                    "malformed_mime")
        ctype=part.get_content_type()
        require(not ctype.startswith("message/"),"nested_message")
        if part.is_multipart():
            require(ctype in {"multipart/mixed","multipart/alternative","multipart/related"}
                    and part.get_content_disposition()!="attachment"
                    and part.get_filename() is None,"unsupported_mime")
            stack.extend((child,depth+1) for child in reversed(part.get_payload()))
        else:
            require(not ctype.startswith("multipart/"),"malformed_mime")
            leaves.append(part)
    return leaves


def attached(part):
    return (part.get_content_disposition()=="attachment"
            or part.get_filename() is not None
            or part.get_content_type() in content.DOCUMENT_TYPES)


def decode_attachment(part):
    """Decode a bounded leaf; reject malformed encodings and unknown types."""
    encoding=str(part.get("Content-Transfer-Encoding","7bit")).strip().casefold()
    raw=part.get_payload(decode=False)
    require(isinstance(raw,str) and len(raw)<=MAX_BYTES,"attachment_encoding")
    try:
        if encoding=="base64":
            encoded=re.sub(rb"[ \t\r\n]",b"",raw.encode("ascii"))
            data=base64.b64decode(encoded,validate=True)
        elif encoding=="quoted-printable":
            encoded=raw.encode("ascii")
            require(not re.search(rb"=(?![0-9A-Fa-f]{2}|\r?\n)",encoded),
                    "attachment_encoding")
            data=quopri.decodestring(encoded)
        elif encoding in {"7bit","8bit","binary"}:
            data=part.get_payload(decode=True)
            require(isinstance(data,bytes),"attachment_encoding")
            require(encoding!="7bit" or data.isascii(),"attachment_encoding")
        else:
            raise Held("attachment_encoding")
    except (UnicodeError,binascii.Error,ValueError) as exc:
        raise Held("attachment_encoding") from None
    require(not part.defects and 0<len(data)<=MAX_DECODED_BYTES,"attachment_size")
    return data


def structured_text(text,app,*,allow_sentences=False):
    """Single shared dispatcher; sentence profile only for sole plain body."""
    if isinstance(text,str) and re.match(r"^\s*type\s*:",content.folded(text)):
        return blocks.analyze(text,app)
    if allow_sentences:
        if isinstance(text,str) and tours.PREFIX.match(content.folded(text)):
            return tours.analyze(text,app)
        if isinstance(text,str) and daily.PREFIX.match(content.folded(text)):
            return daily.analyze(text,app)
        return sentences.analyze(text,app)
    return {"classification":"unclassified","events":[]}


def structured_leaf(part,app):
    """The same exact sole MIME leaf is reparsed at the provenance gate."""
    if part.get_content_type()=="text/html":
        return html_tables.analyze(part.get_content(),app)
    return structured_text(part.get_content(),app,allow_sentences=True)


def analyze(raw,app,key,*,document_reader=documents.isolated_text):
    """Offline prototype; explicit invocation only, no persistence or handoff.

    Result intentionally gives counts, not cross-part date or identity joins.
    A clean parse never proves publicity or grants publication authority.
    """
    base={"classification":"quarantined","quarantineReason":None,
          "attachmentsDetected":0,"attachmentsAnalyzed":0,
          "duplicateAttachments":0,"calendarEvents":0,"calendarRelevantEvents":0,
          "documentHints":0,"documentStructuredCandidates":0,"ocrExplicitPairReviewCount":0,"textHints":0,"structuredCandidates":0,**FLAGS}
    try:
        require(app in content.KEYWORDS and isinstance(key,bytes) and len(key)>=32,
                "invalid_binding")
        require(isinstance(raw,bytes) and 0<len(raw)<=MAX_BYTES,"message_size")
        message=BytesParser(policy=email.policy.default).parsebytes(raw)
        leaves=parts(message)
        for field in ("Subject","From","Auto-Submitted","X-Spam-Flag"):
            values=message.get_all(field,[])
            require(len(values)<=1 and not any(getattr(h,"defects",()) for h in values),
                    "malformed_mime")
        body=content.analyze(message,app)
        if body["classification"]=="quarantined":
            raise Held(body["quarantineReason"] if body["quarantineReason"] in REASONS
                       else "message_held")
        if body["classification"]=="ignored":
            return {**base,"classification":"ignored"}
        attachments=[p for p in leaves if attached(p)]
        require(len(attachments)<=MAX_ATTACHMENTS,"attachment_limit")
        # Validate every name and transfer encoding before invoking any
        # document parser. Do not retain filenames or decoded bytes afterward.
        seen=set()
        jobs=[]
        decoded_total=0
        duplicates=0
        for part in attachments:
            mime=part.get_content_type()
            require(mime in content.DOCUMENT_TYPES,"unsupported_attachment")
            name=part.get_filename() or ""
            folded=content.folded(name)
            require(not content.RESTRICTED.search(folded),"restricted_notice")
            require(not content.CHILD_PRIVATE.search(folded),"child_privacy_risk")
            require(not (content.CANCEL.search(folded) or content.POSTPONE.search(folded)),
                    "event_change_unverified")
            require(not blocks.PERSONAL.search(name),"personal_contact_risk")
            data=decode_attachment(part)
            decoded_total+=len(data)
            require(decoded_total<=MAX_DECODED_BYTES,"attachment_size")
            digest=hashlib.sha256(data).digest()
            # Same bytes declared under incompatible MIME types are ambiguous.
            require(not any(digest==d and mime!=m for m,d in seen),"attachment_mime_conflict")
            if (mime,digest) in seen:
                duplicates+=1
                continue
            seen.add((mime,digest))
            if mime=="text/calendar":
                require(len(data)<=calendar.MAX_BYTES,"calendar_size")
            else:
                require(documents.signature_matches(mime,data),"document_signature_or_size")
            jobs.append((mime,data))
        counts={"attachmentsDetected":len(attachments),"attachmentsAnalyzed":0,
                "duplicateAttachments":duplicates,"calendarEvents":0,
                "calendarRelevantEvents":0,"documentHints":0,
                "textHints":int(body["classification"]=="discovery_hint"),
                "structuredCandidates":0,"documentStructuredCandidates":0,"ocrExplicitPairReviewCount":0}
        for mime,data in jobs:
            if mime=="text/calendar":
                result=calendar.analyze(data,app,key)
            else:
                result=documents.analyze(mime,data,app,reader=document_reader)
            if result["classification"]=="quarantined" or not result["documentAnalyzed"]:
                reason=result.get("quarantineReason")
                raise Held(reason if reason in REASONS else "document_held")
            counts["attachmentsAnalyzed"]+=1
            if mime=="text/calendar":
                counts["calendarEvents"]+=result["eventCount"]
                counts["calendarRelevantEvents"]+=result["relevantEventCount"]
            else:
                counts["documentHints"]+=int(bool(result["dates"]))
                if len(attachments)==1 and mime=="application/pdf":
                    counts["documentStructuredCandidates"]=result.get("structuredResearchCount",0)
                if len(attachments)==1 and mime.startswith("image/"):
                    counts["ocrExplicitPairReviewCount"]=result.get("ocrExplicitPairReviewCount",0)
        # Recognize an explicit labelled block only from one unambiguous
        # plain-text body. Never combine alternatives or attachment fragments.
        text_parts=[p for p in leaves if not attached(p) and p.get_content_type()=="text/plain"]
        structured=None
        if len(leaves)==1 and not attachments and leaves[0].get_content_type() in {"text/plain","text/html"}:
            structured=structured_leaf(leaves[0],app)
        elif len(text_parts)==1:
            structured=structured_text(text_parts[0].get_content(),app)
        if structured is not None:
            if structured["classification"]=="quarantined":
                raise Held(structured["quarantineReason"]
                           if structured["quarantineReason"] in REASONS else "structured_held")
            counts["structuredCandidates"]=len(structured["events"])
        classification = ("private_review" if attachments or counts["textHints"] or
                          counts["structuredCandidates"] else "unclassified")
        return {**base,**counts,"classification":classification}
    except Held as exc:
        return {**base,"quarantineReason":str(exc)}
    except Exception:
        return {**base,"quarantineReason":"mime_analysis_held"}


def analyze_spreadsheet_fixture(source,app,key,*,uid,purpose="discovery"):
    """Explicit synthetic entry point; no change to ordinary mail admission."""
    from scripts import ondes_mail_spreadsheet_mime as spreadsheet
    return spreadsheet.analyze(source,app,key,uid=uid,purpose=purpose)
