"""Narrow French announcement sentence recognition for offline research.

Only whole, explicit sentences with quoted names and bounded fields.
No NLP model, no inference, no network. Output is the same transient
private row schema as explicit event blocks, never persisted or published.
Unsupported prose is left to the existing hint-only path.
"""
import re
from scripts import ondes_mail_content as content
from scripts import ondes_mail_event_blocks as blocks

MAX_SENTENCE=500
NAME=r"«[ \t]*(?P<name>[^«»\r\n]{1,200}?)[ \t]*»"
VENUE=r"«[ \t]*(?P<venue>[^«»\r\n]{1,200}?)[ \t]*»"
CITY=r"\((?P<city>[^()«»\r\n]{1,100})\)"
DAY=r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|\d{1,2}(?:er)?[ \t]+[A-Za-zÀ-ÿ]+[ \t]+\d{4})"
HOUR=r"(?:[01]?\d|2[0-3])(?:h(?:[0-5]\d)?|:[0-5]\d)"
SINGLE=r"le[ \t]+(?P<date>"+DAY+r")(?:[ \t]+à[ \t]+(?P<time>"+HOUR+r"))?"
SPAN=r"du[ \t]+(?P<date>"+DAY+r")[ \t]+au[ \t]+(?P<endDate>"+DAY+r")"
LOCATION=r"[ \t]+(?:à|au)[ \t]+"+VENUE+r"[ \t]+"+CITY
PATTERNS={
    "grossesondes":[
        ("Concert",re.compile(r"Concert de[ \t]+"+NAME+r"[ \t]+"+SINGLE+LOCATION+r"\.?",re.I)),
        ("Festival",re.compile(r"Le festival[ \t]+"+NAME+r"[ \t]+aura lieu[ \t]+"+SPAN+LOCATION+r"\.?",re.I)),
    ],
    "ptitesondes":[
        ("Sortie jeunesse",re.compile(r"(?:Le spectacle jeunesse|Le conte jeunesse)[ \t]+"+NAME+
             r"[ \t]+aura lieu[ \t]+"+SINGLE+LOCATION+
             r"(?:[ \t]*,[ \t]*(?P<age>à partir de \d{1,2} ans|\d{1,2} à \d{1,2} ans))?\.?",re.I)),
    ],
}


def analyze(text,app):
    base={"classification":"unclassified","events":[],"quarantineReason":None,
          "privateTransientOnly":True,**blocks.FLAGS}
    try:
        if app not in PATTERNS or not isinstance(text,str) or not 0<len(text)<=content.MAX_TEXT:
            return {**base,"classification":"quarantined","quarantineReason":"content_limit"}
        folded=content.folded(text)
        # Do not impose the sentence parser's stricter free-field rules
        # on unrelated ordinary correspondence. The outer MIME security
        # guard still examines every message.
        if not re.match(r"^\s*(?:concert de|le festival|le spectacle jeunesse|le conte jeunesse)\s+«",folded):
            return base
        for pattern,reason in (
            (content.RESTRICTED,"restricted_notice"),(content.CHILD_PRIVATE,"child_privacy_risk"),
            (content.CANCEL,"event_change_unverified"),(content.POSTPONE,"event_change_unverified"),
            (blocks.PERSONAL,"personal_contact_risk")):
            if pattern.search(folded if pattern is not blocks.PERSONAL else text):
                return {**base,"classification":"quarantined","quarantineReason":reason}
        # One sentence per paragraph, no header/body or cross-paragraph
        # inheritance. Unrecognized or partial paragraphs suppress ALL rows.
        normalized=text.replace("\r\n","\n").strip()
        if "\r" in normalized or not normalized:
            return base
        paragraphs=re.split(r"\n[ \t]*\n+",normalized)
        if not 1<=len(paragraphs)<=blocks.MAX_BLOCKS:
            return base
        rows=[]
        for paragraph in paragraphs:
            if not 0<len(paragraph)<=MAX_SENTENCE or "\n" in paragraph or "\t" in paragraph:
                return base
            matches=[(kind,pat.fullmatch(paragraph)) for kind,pat in PATTERNS[app]]
            matches=[(kind,m) for kind,m in matches if m is not None]
            if len(matches)!=1:
                return base
            kind,match=matches[0]
            values=match.groupdict()
            name=values["name"].strip()
            # A colon, control, link or hidden directional marker in a
            # free field is deliberately outside this small profile.
            for field in ("name","venue","city"):
                value=values[field]
                if (not value.strip() or any(c in value for c in ":<>") or
                    any(ord(c)<32 or 0x200b<=ord(c)<=0x200f or 0x202a<=ord(c)<=0x202e
                        or 0x2060<=ord(c)<=0x206f for c in value)):
                    return base
            lines=["Type : "+kind,
                   ("Artistes : " if kind=="Concert" else "Titre : ")+name,
                   "Date : "+values["date"],"Salle : "+values["venue"].strip(),
                   "Ville : "+values["city"].strip()]
            for field,label in (("time","Heure"),("endDate","Date de fin"),("age","Age")):
                if values.get(field):
                    lines.append(label+" : "+values[field])
            row=blocks.parse_block(lines,app)
            if row not in rows:
                rows.append(row)
        return {**base,"classification":"structured_research","events":rows,
                "duplicateBlocks":len(paragraphs)-len(rows)}
    except (blocks.Held,ValueError,TypeError):
        return {**base,"classification":"quarantined","quarantineReason":"structured_held"}
