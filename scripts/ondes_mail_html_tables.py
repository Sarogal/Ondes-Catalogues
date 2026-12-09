"""Bounded HTML table profile; no browser, network, CSS, or cell inheritance."""
from html.parser import HTMLParser
import re
import unicodedata

from scripts import ondes_mail_content as content
from scripts import ondes_mail_event_blocks as blocks
from scripts import ondes_mail_tour_tables as tours
from scripts import ondes_mail_festival_daily as daily

TABLE=re.compile(r"<\s*table\b",re.I)
MAX_ROWS=21  # header + at most 20 data rows
MAX_COLUMNS=18
WRAPPERS={"html","body","div","main","section","article"}
INLINE={"b","strong","i","em","span"}
CAPTIONS={"concerts":"Concert","festivals":"Festival","sorties":"Sortie",
          "sorties jeunesse":"Sortie jeunesse","lieux permanents":"Lieu permanent"}


def require(ok,reason="html_table_held"):
    blocks.require(ok,reason)


class Table(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[]
        self.rows=[]
        self.caption=None
        self.buffer=[]
        self.cells=[]
        self.tables=0
        self.closed=False

    def handle_starttag(self,tag,attrs):
        parent=self.stack[-1] if self.stack else None
        # Reject all visibility/layout attributes, merged cells, scripts,
        # styles, anchors, images and active/remote content. Only column scope
        # on a header is harmless. No CSS interpretation or resource access.
        require(not attrs or (tag=="th" and attrs==[("scope","col")]))
        require(len(self.stack)<content.MAX_HTML_DEPTH)
        if tag in WRAPPERS:
            require(parent is None or parent in WRAPPERS)
        elif tag=="table":
            require(parent is None or parent in WRAPPERS)
            require(self.tables==0)
            self.tables+=1
        elif tag=="caption":
            require(parent=="table" and self.caption is None and not self.rows)
            self.buffer=[]
        elif tag in {"thead","tbody"}:
            require(parent=="table")
        elif tag=="tr":
            require(parent in {"table","thead","tbody"} and len(self.rows)<MAX_ROWS)
            self.cells=[]
        elif tag in {"th","td"}:
            require(parent=="tr" and len(self.cells)<MAX_COLUMNS)
            require(tag==("th" if not self.rows else "td"))
            self.buffer=[]
        elif tag in INLINE:
            require(parent in INLINE|{"caption","th","td"})
        elif tag=="br":
            require("caption" in self.stack and not any(t in self.stack for t in ("th","td")))
            self.buffer.append("\n")
            return
        else:
            raise blocks.Held("html_table_held")
        self.stack.append(tag)

    def handle_startendtag(self,tag,attrs):
        require(tag=="br")
        self.handle_starttag(tag,attrs)

    def handle_endtag(self,tag):
        require(bool(self.stack) and self.stack[-1]==tag)
        self.stack.pop()
        if tag in {"caption","th","td"}:
            raw="".join(self.buffer)
            require(not any(unicodedata.category(c) in {"Cf","Cs"} or
                            (unicodedata.category(c)=="Cc" and c not in "\t\r\n")
                            for c in raw))
            require(not any(c in raw for c in "|<>"))
            if tag=="caption":
                self.caption="\n".join(" ".join(line.split()) for line in raw.split("\n")).strip()
                require(len(self.caption)<=4000)
            else:
                value=" ".join(raw.split())
                require(len(value)<=blocks.MAX_LINE)
                self.cells.append(value)
            self.buffer=[]
        elif tag=="tr":
            require(bool(self.cells))
            self.rows.append(self.cells)
            self.cells=[]
        elif tag=="table":
            self.closed=True

    def handle_data(self,data):
        if any(t in self.stack for t in ("caption","th","td")):
            # Ordinary HTML whitespace is visually collapsed. Only explicit
            # BR in a caption creates a metadata line.
            self.buffer.append(re.sub(r"[\r\n\t]+"," ",data))
        else:
            require(not data.strip())

    def handle_comment(self,data):
        raise blocks.Held("html_table_held")

    def handle_decl(self,decl):
        require(decl.casefold()=="doctype html" and not self.stack and not self.tables)

    def unknown_decl(self,data):
        raise blocks.Held("html_table_held")

    def handle_pi(self,data):
        raise blocks.Held("html_table_held")


def guards(value):
    folded=content.folded(value)
    for pattern,reason in (
        (content.RESTRICTED,"restricted_notice"),(content.CHILD_PRIVATE,"child_privacy_risk"),
        (content.CANCEL,"event_change_unverified"),(content.POSTPONE,"event_change_unverified")):
        require(not pattern.search(folded),reason)
    require(not blocks.PERSONAL.search(value),"personal_contact_risk")


def spreadsheet_guards(values,*,allow_change_status=False):
    """Check original cells and joined privacy text without ISO-date artifacts.

    Only a match entirely within two adjacent, independently validated
    ISO date cells may be exempted from the aggregate phone scan.
    No text is replaced and individual-cell checks remain unchanged.
    """
    values=list(values)
    exact_status={"annule","annulee","reporte","reportee"}
    original=" ".join(values)
    folded=content.folded(original)
    require(not content.RESTRICTED.search(folded),"restricted_notice")
    require(not content.CHILD_PRIVATE.search(folded),"child_privacy_risk")
    for value in values:
        require(not blocks.PERSONAL.search(value),"personal_contact_risk")
    # Keep the original text intact. Exempt only a match crossing the
    # separator of two adjacent, independently validated ISO date cells.
    # A match involving any other cell remains suspicious, even when it
    # overlaps an exempt match. Bound work by the original text length.
    spans=[]
    offset=0
    for value in values:
        valid=False
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",value):
            try:
                valid=blocks.day(value)==value
            except blocks.Held:
                pass
        spans.append((offset,offset+len(value),valid))
        offset+=len(value)+1
    exempt={}
    for (left_start,left_end,left_valid),(right_start,right_end,right_valid) in zip(spans,spans[1:]):
        if left_valid and right_valid:
            # Search only inside the fixed-length date pair, then bind
            # exact offsets. No change to matches outside these dates.
            for pos in range(left_start,left_end):
                match=blocks.PERSONAL.match(original,pos)
                if match is not None and right_start<match.end()<=right_end:
                    exempt[pos]=match.end()
    # The combined regex may have overlapping telephone matches. Resume
    # after the start of an exempt match, not its end, to inspect them too.
    pos=0
    while True:
        match=blocks.PERSONAL.search(original,pos)
        if match is None:
            break
        require(exempt.get(match.start())==match.end(),"personal_contact_risk")
        pos=match.start()+1
    scan=" ".join(v if not allow_change_status or
                  content.folded(v.strip()) not in exact_status else " [status] "
                  for v in values)
    folded_scan=content.folded(scan)
    require(not (content.CANCEL.search(folded_scan) or content.POSTPONE.search(folded_scan)),
            "event_change_unverified")


def generic(caption,rows,app):
    labels=rows[0]
    keys=[blocks.ALIASES.get(content.folded(s.replace("’","'"))) for s in labels]
    require(all(keys) and len(keys)==len(set(keys)))
    kind=CAPTIONS.get(content.folded(caption or ""))
    require((kind is not None and "kind" not in keys) or
            (not caption and "kind" in keys))
    result=[]
    slots={}
    for values in rows[1:]:
        lines=["Type : "+kind] if kind else []
        lines.extend(label+" : "+value for label,value in zip(labels,values) if value)
        row=blocks.parse_block(lines,app)
        if row["kind"]=="festival":
            slot=("festival",content.folded(row["title"]),content.folded(row["city"]),row["date"][:4])
        else:
            slot=(row["kind"],row.get("date"),content.folded(row["venue"]),
                  content.folded(row["city"]),content.folded(row.get("title","")))
        if slot in slots:
            require(slots[slot]==row,"html_slot_conflict")
            continue
        slots[slot]=row
        result.append(row)
    return result,len(rows)-1-len(result)


def analyze(text,app):
    base={"classification":"unclassified","events":[],"quarantineReason":None,
          "privateTransientOnly":True,**blocks.FLAGS}
    if not isinstance(text,str) or not TABLE.search(text):
        return base
    try:
        require(app in blocks.KINDS and 0<len(text)<=content.MAX_TEXT,"content_limit")
        guards(text)
        parser=Table()
        parser.feed(text)
        parser.close()
        require(not parser.stack and parser.tables==1 and parser.closed)
        rows=parser.rows
        require(2<=len(rows)<=MAX_ROWS and all(len(r)==len(rows[0]) for r in rows))
        caption=parser.caption or ""
        guards("\n".join([caption]+[" | ".join(r) for r in rows]))
        # Reuse the exact same scope and conflict rules as the text profiles.
        if tours.PREFIX.match(content.folded(caption)):
            return tours.analyze("\n".join([caption]+[" | ".join(r) for r in rows]),app)
        if daily.PREFIX.match(content.folded(caption)):
            return daily.analyze("\n".join([caption]+[" | ".join(r) for r in rows]),app)
        events,duplicates=generic(caption,rows,app)
        return {**base,"classification":"structured_research","events":events,
                "duplicateBlocks":duplicates}
    except blocks.Held as exc:
        return {**base,"classification":"quarantined","quarantineReason":str(exc)}
    except (ValueError,TypeError,OverflowError,KeyError,IndexError):
        return {**base,"classification":"quarantined","quarantineReason":"html_table_held"}
