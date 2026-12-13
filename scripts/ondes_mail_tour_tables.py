"""Conservative tour tables for the offline private discovery path.

Only explicit shared billing plus individually complete rows. Never
infer guests, year, geography, date ranges or scheduling. All rows
are transient, and any unrecognized/contradictory row holds the batch.
"""
import re
import unicodedata

from scripts import ondes_mail_content as content
from scripts import ondes_mail_event_blocks as blocks

PREFIX=re.compile(r"^\s*tournee\s*[-–—]\s*artistes communs a toutes les dates\s*:",re.I)
HEADER=re.compile(r"Tournée\s*[-–—]\s*Artistes communs à toutes les dates\s*:\s*«([^«»\r\n]{1,200})»",re.I)
COLUMNS=("Date","Salle","Ville","Heure","Invités","Tarif")
MAX_ROWS=min(blocks.MAX_BLOCKS,content.MAX_DATES)


def clean(value):
    blocks.require(not any(unicodedata.category(c) in {"Cc","Cf","Cs"} for c in value)
                   and not any(c in value for c in "<>«»|"),"tour_field_held")
    return blocks.field_text(value)


def cells(line):
    blocks.require(len(line)<=blocks.MAX_LINE and "\t" not in line,"tour_row_held")
    return [value.strip() for value in line.split("|")]


def analyze(text,app):
    base={"classification":"unclassified","events":[],"quarantineReason":None,
          "privateTransientOnly":True,**blocks.FLAGS}
    if not isinstance(text,str) or not PREFIX.match(content.folded(text)):
        return base
    def held(reason):
        return {**base,"classification":"quarantined","quarantineReason":reason}
    try:
        blocks.require(app=="grossesondes","kind_outside_scope")
        blocks.require(0<len(text)<=content.MAX_TEXT,"content_limit")
        folded=content.folded(text)
        for pattern,reason in (
            (content.RESTRICTED,"restricted_notice"),(content.CHILD_PRIVATE,"child_privacy_risk"),
            (content.CANCEL,"event_change_unverified"),(content.POSTPONE,"event_change_unverified")):
            blocks.require(not pattern.search(folded),reason)
        blocks.require(not blocks.PERSONAL.search(text),"personal_contact_risk")
        normalized=text.replace("\r\n","\n").strip()
        blocks.require("\r" not in normalized,"tour_row_held")
        lines=normalized.split("\n")
        blocks.require(4<=len(lines)<=MAX_ROWS+2,"tour_limit")
        header=HEADER.fullmatch(lines[0])
        blocks.require(header is not None,"tour_header_held")
        shared=clean(header[1].strip())
        # Exact prefix of required fields; optional columns can be absent,
        # but their identity and order cannot change across rows.
        columns=cells(lines[1])
        folded_columns=[content.folded(c) for c in columns]
        expected=[content.folded(c) for c in COLUMNS]
        blocks.require(folded_columns[:3]==expected[:3]
                       and len(columns)==len(set(folded_columns))
                       and all(c in expected[3:] for c in folded_columns[3:])
                       and [expected.index(c) for c in folded_columns[3:]]==
                           sorted(expected.index(c) for c in folded_columns[3:]),"tour_header_held")
        unique=[]
        slots={}
        for line in lines[2:]:
            values=cells(line)
            blocks.require(len(values)==len(columns),"tour_row_held")
            fields=dict(zip(folded_columns,values))
            day,venue,city=(clean(fields[k]) for k in ("date","salle","ville"))
            # A blank optional cell means unspecified. No carry-forward.
            guests=fields.get("invites","")
            bill=shared
            if guests:
                bill+=" ; "+clean(guests)
            event=["Type : Concert","Artistes : "+bill,"Date : "+day,
                   "Salle : "+venue,"Ville : "+city]
            if fields.get("heure"):
                event.append("Heure : "+clean(fields["heure"]))
            if fields.get("tarif"):
                event.append("Tarif : "+clean(fields["tarif"]))
            row=blocks.parse_block(event,app)
            slot=(row["date"],content.folded(row["venue"]),content.folded(row["city"]))
            # Exact duplicate rows collapse; conflicting billing, time
            # or price for the same date and place holds the entire table.
            if slot in slots:
                blocks.require(slots[slot]==row,"tour_slot_conflict")
                continue
            slots[slot]=row
            unique.append(row)
        return {**base,"classification":"structured_research","events":unique,
                "duplicateBlocks":len(lines)-2-len(unique)}
    except blocks.Held as exc:
        return held(str(exc))
    except (ValueError,TypeError,OverflowError):
        return held("tour_row_held")
