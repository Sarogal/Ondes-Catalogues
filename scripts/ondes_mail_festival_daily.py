"""Explicit festival daily lineups; transient private research only."""
import datetime as dt
import re
import unicodedata

from scripts import ondes_mail_content as content
from scripts import ondes_mail_event_blocks as blocks

PREFIX=re.compile(r"^\s*programmation journaliere du festival\s*:",re.I)
MODES={"partielle":"partial","complete":"complete","nouvelles annonces":"additions"}
MAX_DAYS=18


def clean(value):
    blocks.require(not any(unicodedata.category(c) in {"Cc","Cf","Cs"} for c in value)
                   and not any(c in value for c in "<>«»|"),"festival_field_held")
    return blocks.field_text(value)


def names(value):
    result=[clean(n.strip()) for n in re.split(r";| \+ ",value)]
    blocks.require(0<len(result)<=blocks.MAX_NAMES and
                   len({content.folded(n) for n in result})==len(result),
                   "artist_list_ambiguous")
    return result


def analyze(text,app):
    base={"classification":"unclassified","events":[],"quarantineReason":None,
          "privateTransientOnly":True,**blocks.FLAGS}
    if not isinstance(text,str) or not PREFIX.match(content.folded(text)):
        return base
    try:
        blocks.require(app=="grossesondes","kind_outside_scope")
        blocks.require(0<len(text)<=content.MAX_TEXT,"content_limit")
        folded=content.folded(text)
        for pattern,reason in (
            (content.RESTRICTED,"restricted_notice"),(content.CHILD_PRIVATE,"child_privacy_risk"),
            (content.CANCEL,"event_change_unverified"),(content.POSTPONE,"event_change_unverified")):
            blocks.require(not pattern.search(folded),reason)
        blocks.require(not blocks.PERSONAL.search(text),"personal_contact_risk")
        normalized=text.replace("\r\n","\n").strip("\n")
        blocks.require(not any(unicodedata.category(c) in {"Cc","Cf","Cs"}
                               and c!="\n" for c in normalized),"festival_field_held")
        lines=normalized.split("\n")
        blocks.require(8<=len(lines)<=MAX_DAYS+8 and
                       all(0<len(line)<=blocks.MAX_LINE for line in lines),"festival_daily_limit")
        label,_,mode=lines[0].partition(":")
        blocks.require(content.folded(label.strip())=="programmation journaliere du festival"
                       and content.folded(mode.strip()) in MODES,"festival_daily_header")
        mode=MODES[content.folded(mode.strip())]
        expected=("festival","date de debut","date de fin","salle","ville")
        metadata=[]
        for line,key in zip(lines[1:6],expected):
            label,sep,value=line.partition(":")
            blocks.require(sep and content.folded(label.strip())==key,"festival_daily_header")
            metadata.append(label.strip()+" : "+clean(value.strip()))
        offset=6
        if content.folded(lines[offset]).startswith("programmation generale"):
            label,sep,value=lines[offset].partition(":")
            blocks.require(sep and content.folded(label.strip())=="programmation generale",
                           "festival_daily_header")
            general=names(value.strip())
            metadata.append("Artistes : "+" ; ".join(general))
            offset+=1
        else:
            general=None
        blocks.require(content.folded(lines[offset].strip())=="date | artistes",
                       "festival_daily_header")
        row=blocks.parse_block(["Type : Festival",*metadata],app)
        start=dt.date.fromisoformat(row["date"])
        end=dt.date.fromisoformat(row["endDate"])
        daily={}
        duplicates=0
        data=lines[offset+1:]
        blocks.require(1<=len(data)<=MAX_DAYS,"festival_daily_limit")
        for line in data:
            cells=line.split("|")
            blocks.require(len(cells)==2,"festival_daily_row")
            day=blocks.day(clean(cells[0].strip()))
            blocks.require(start<=dt.date.fromisoformat(day)<=end,"festival_daily_outside_edition")
            artists=names(cells[1].strip())
            if day in daily:
                blocks.require(daily[day]==artists,"festival_daily_conflict")
                duplicates+=1
            else:
                daily[day]=artists
        if mode=="complete":
            # Never manufacture missing dates; a complete schedule must
            # explicitly enumerate each calendar day in this narrow profile.
            blocks.require(len(daily)==(end-start).days+1,"festival_daily_incomplete")
        row["lineupByDate"]={day:daily[day] for day in sorted(daily)}
        row["dailyLineupScope"]=mode
        # The independently stated general list is never copied to any day.
        return {**base,"classification":"structured_research","events":[row],
                "duplicateBlocks":duplicates}
    except blocks.Held as exc:
        return {**base,"classification":"quarantined","quarantineReason":str(exc)}
    except (ValueError,TypeError,OverflowError,IndexError):
        return {**base,"classification":"quarantined","quarantineReason":"festival_daily_row"}
