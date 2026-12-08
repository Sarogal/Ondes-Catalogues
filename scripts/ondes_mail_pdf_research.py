"""Strict single-page PDF text research profile, never an event approval.

The worker provides untrusted extracted text, not visual/layout proof.
No OCR, page stitching, body/attachment joining or nominative persistence.
"""
import re
import unicodedata

from scripts import ondes_mail_content as content
from scripts import ondes_mail_event_blocks as blocks
from scripts import ondes_mail_tour_tables as tours
from scripts import ondes_mail_festival_daily as daily

BLOCK_PREFIX=re.compile(r"^\s*type\s*:",re.I)


def profile(text):
    folded=content.folded(text)
    if BLOCK_PREFIX.match(folded):
        return blocks.analyze
    if tours.PREFIX.match(folded):
        return tours.analyze
    if daily.PREFIX.match(folded):
        return daily.analyze
    return None


def analyze(raw,app):
    base={"classification":"unclassified","events":[],"quarantineReason":None,
          "privateTransientOnly":True,**blocks.FLAGS}
    def held(reason):
        return {**base,"classification":"quarantined","quarantineReason":reason}
    if not isinstance(raw,str) or not 0<len(raw)<=content.MAX_TEXT or app not in blocks.KINDS:
        return held("content_limit")
    # Inspect the entire extraction before discarding page separators.
    folded=content.folded(raw)
    for pattern,reason in (
        (content.RESTRICTED,"restricted_notice"),(content.CHILD_PRIVATE,"child_privacy_risk"),
        (content.CANCEL,"event_change_unverified"),(content.POSTPONE,"event_change_unverified")):
        if pattern.search(folded):
            return held(reason)
    text=raw.replace("\r\n","\n").strip(" \n")
    # Poppler emits a trailing form feed for one page. Any additional
    # separator is a page boundary, including an empty trailing page.
    if text.endswith("\f"):
        text=text[:-1].rstrip(" \n")
    selected=profile(text)
    if selected is None:
        return base
    if "\f" in text:
        return held("pdf_page_binding_held")
    if any(unicodedata.category(c) in {"Cf","Cs"} or
           (unicodedata.category(c)=="Cc" and c!="\n") for c in text):
        return held("pdf_layout_held")
    if blocks.PERSONAL.search(text):
        return held("personal_contact_risk")
    # Preserve the exact line and field boundaries. Do not repair
    # wrapping or reconstruct a table from whitespace.
    result=selected(text,app)
    if result["classification"]!="structured_research":
        return result
    slots={}
    for row in result["events"]:
        if row["kind"]=="festival":
            slot=("festival",content.folded(row["title"]),content.folded(row["city"]),row["date"][:4])
        else:
            slot=(row["kind"],row.get("date"),content.folded(row["venue"]),
                  content.folded(row["city"]),content.folded(row.get("title","")))
        if slot in slots and slots[slot]!=row:
            return held("pdf_slot_conflict")
        slots[slot]=row
    return result
