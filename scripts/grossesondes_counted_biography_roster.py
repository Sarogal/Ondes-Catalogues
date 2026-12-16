"""Read counted genre-labelled artist biographies on a signed edition page.

Only explicit daily programme blocks with a matching announced count supply
names. Text below the first line break is biography, never artist evidence.
No network, no geography, no historical lineup inheritance.
"""
from datetime import date, timedelta
import re
from urllib.parse import urlsplit

from grossesondes_official_html_edition import VisibleText, fold, CANCEL, MONTHS
from grossesondes_linked_edition_detail import detail_periods
from grossesondes_linked_edition_leads import base_name, normalized, same_brand
from grossesondes_visible_artist_cards import Parser
from grossesondes_structured_edition import no_same_edition_jsonld_contradiction

DAY = re.compile(r"(lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)"
                 r"\s+(\d{1,2})\s+([a-z]+)\s+(20[2-4]\d)")
WEEKDAYS = ("lundi","mardi","mercredi","jeudi","vendredi","samedi","dimanche")
COUNT = re.compile(r"\b(\d{1,3})\s+(?:premiers?\s+|nouveaux\s+)?"
                   r"(?:noms|groupes|artistes)\s+(?:de\s+l.affiche|annonces|"
                   r"au\s+programme|de\s+la\s+programmation)\b")
GENRE = re.compile(r"\b(?:rock|metal|punk|hardcore|crossover|grindcore|"
                   r"metalcore|deathcore|ska|doom|stoner|sludge|thrash|noise|"
                   r"gothique|grunge|crust)\b")
HEADING_TAGS = {"h1","h2","h3","h4","h5","h6"}
BLOCK_TAGS = HEADING_TAGS | {"p"}


class BioBlocks(VisibleText):
    def __init__(self):
        super().__init__()
        self.active = None
        self.active_depth = None
        self.blocks = []
        self.structural_rejection = None
    def finish_block(self):
        tag, parts = self.active
        lines = [" ".join(" ".join(line).split()) for line in parts]
        if any(lines):
            self.blocks.append((tag, lines))
        self.active = None
        self.active_depth = None

    def handle_starttag(self, tag, attrs):
        if tag in ("nav","footer","aside","header","form"):
            attrs = list(attrs) + [("hidden", "")]
        super().handle_starttag(tag, attrs)
        if self.hidden():
            return
        if tag in BLOCK_TAGS:
            if self.active is not None:
                # A CMS may emit an empty outer <p> before its actual
                # paragraphs. Browsers implicitly close that paragraph.
                # Never concatenate two nonempty programme blocks.
                previous, parts = self.active
                if (previous == "p" and tag in HEADING_TAGS
                        and len(self.stack) >= 2
                        and self.stack[-2] == ("p", False)):
                    # A directly following visible heading implicitly closes
                    # a paragraph in HTML. Preserve its text as a separate
                    # block, and remove only that paragraph from the stack.
                    # Never repair nested headings or ambiguous inline markup.
                    self.finish_block()
                    del self.stack[-2]
                elif previous != "p" or any(
                        piece.strip() for line in parts for piece in line):
                    # Only bounded structural metadata; never page text or attributes.
                    line, column = self.getpos()
                    self.structural_rejection = {
                        "previous_tag": previous, "incoming_tag": tag,
                        "previous_nonempty": any(
                            bool(piece.strip()) for part in parts for piece in part),
                        "completed_blocks": len(self.blocks),
                        "active_on_stack": (self.active_depth is not None
                            and self.active_depth < len(self.stack)
                            and self.stack[self.active_depth][0] == previous),
                        "intervening_depth": (len(self.stack) - 2 - self.active_depth
                            if self.active_depth is not None else None),
                        "line": line, "column": column,
                    }
                    raise ValueError("Nested nonempty programme blocks")
                self.active = None
            self.active = (tag, [[]])
            self.active_depth = len(self.stack) - 1
        elif tag == "br" and self.active:
            attributes = dict(attrs)
            if ("hidden" not in attributes
                    and attributes.get("aria-hidden") != "true"
                    and not re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                                      attributes.get("style") or "", re.I)):
                self.active[1].append([])
    def handle_data(self, data):
        if self.active and not self.hidden():
            self.active[1][-1].append(data)
        super().handle_data(data)
    def handle_endtag(self, tag):
        was_hidden = self.hidden()
        super().handle_endtag(tag)
        if self.active is None or self.active_depth < len(self.stack):
            return
        # The matching stack frame has actually been removed. A CMS can
        # omit </p> before closing its container. Preserve the visible
        # paragraph as a separate block; do not retain a stale active frame.
        # Never repair a heading implicitly or a closure from hidden markup.
        if was_hidden or (tag != self.active[0] and self.active[0] != "p"):
            raise ValueError("Ambiguous programme block closure")
        self.finish_block()


def counted_biography_roster(html, row, today, good_artist, *, diagnostic=None):
    if diagnostic is None:
        diagnostic = {}
    diagnostic.pop("structural_rejection", None)
    diagnostic.update(outcome="NOT_CHECKED", headings=0, periods=0,
                      announced_counts=0, matched_days=0, artist_labels=0)
    def reject(reason):
        diagnostic["outcome"] = reason
        return []
    if not isinstance(html,str) or not 0 < len(html) <= 650_000:
        return reject("INVALID_HTML")
    try:
        start,end = date.fromisoformat(row["startDate"]),date.fromisoformat(row["endDate"])
        site = urlsplit(row["officialSite"])
        if (site.scheme != "https" or not site.path.strip("/")
                or not date.fromisoformat(today) <= start <= end
                or start.year != end.year or not 1 <= (end-start).days <= 7):
            return reject("SIGNED_EDITION_NOT_ELIGIBLE")
        brand = base_name(row["name"])
        if len(brand.replace(" ","")) < 8:
            return reject("SIGNED_BRAND_NOT_ELIGIBLE")
        diagnostic["outcome"] = "DOM_PARSE_REJECTED"
        parser=Parser()
        parser.feed(html)
        parser.close()
        nodes=list(parser.root.walk())
        periods=detail_periods(nodes,start.year)
        # One exact printed period, with only contained individual days.
        from grossesondes_official_html_edition import dominant_visible_range
        diagnostic["periods"] = len(periods or ())
        if not periods or dominant_visible_range(periods)!=(start,end):
            return reject("DATE_BLOCKS_UNPROVEN")
        diagnostic["outcome"] = "VISIBLE_BLOCK_PARSE_REJECTED"
        blocks=BioBlocks()
        try:
            blocks.feed(html)
            blocks.close()
        except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):
            if blocks.structural_rejection is not None:
                diagnostic["structural_rejection"] = blocks.structural_rejection
            return reject("VISIBLE_BLOCK_PARSE_REJECTED")
        headings=[" ".join(lines) for tag,lines in blocks.blocks if tag=="h1"]
        diagnostic["headings"] = len(headings)
        if len(headings)!=1 or not same_brand(headings[0],brand):
            return reject("TITLE_IDENTITY_UNPROVEN")
        if set(re.findall(r"\b20[2-4]\d\b",headings[0]))!={str(start.year)}:
            return reject("TITLE_YEAR_UNPROVEN")
        # An edition-labelled heading may not name an unrelated side event.
        tail=normalized(headings[0])[len(brand):].strip()
        if re.search(r"\b(?:warm up|warmup|after party|afterparty|off festival|"
                     r"billetterie|annulation|tournee)\b",tail):
            return reject("AUXILIARY_EVENT_TITLE")
        if not no_same_edition_jsonld_contradiction(html,row["name"],start,end):
            return reject("STRUCTURED_EDITION_CONFLICT")
        diagnostic["outcome"] = "INVALID_PROGRAMME_INPUT"
        names,days,counts=[],[],set()
        active=False
        started=False
        for tag,lines in blocks.blocks:
            text=" ".join(lines)
            plain=normalized(text)
            if tag in HEADING_TAGS:
                if CANCEL.search(fold(text)):
                    return reject("SENSITIVE_HEADING") 
                match=DAY.fullmatch(plain)
                if match:
                    day=date(int(match[4]),MONTHS[match[3]],int(match[2]))
                    if (not start<=day<=end or day.weekday()!=WEEKDAYS.index(match[1])
                            or days and day<=days[-1]):
                        return reject("DAY_HEADING_CONFLICT")
                    days.append(day)
                    diagnostic["matched_days"] = len(days)
                    active=started=True
                else:
                    active=False
                continue
            if not started:
                if brand in plain:
                    if CANCEL.search(fold(text)):
                        return reject("SENSITIVE_EDITION_ANNOUNCEMENT")
                    counts.update(int(n) for n in COUNT.findall(fold(text)))
                    diagnostic["announced_counts"] = len(counts)
                continue
            if not active or tag!="p" or len(lines)<2:
                continue
            # Explicit name (genre) followed by a nonempty biography.
            if not lines[0] or not any(lines[1:]):
                continue
            match=re.fullmatch(r"(.{2,110}?)\s*\(([^()]{2,70})\)",lines[0])
            if not match or not GENRE.search(normalized(match[2])):
                continue
            name=good_artist(match[1])
            if not name or CANCEL.search(fold(lines[0])):
                return reject("ARTIST_LABEL_REJECTED")
            names.append(name)
            diagnostic["artist_labels"] = len(names)
        expected=[start+timedelta(days=n) for n in range((end-start).days+1)]
        keys={normalized(n).replace(" ","") for n in names}
        old=row.get("lineup")
        if days!=expected:
            return reject("INCOMPLETE_DAY_COVERAGE")
        if len(counts)!=1:
            return reject("ANNOUNCED_COUNT_UNPROVEN")
        if not 2<=len(names)<=80 or len(names)!=len(keys) or counts!={len(names)}:
            return reject("ARTIST_COUNT_MISMATCH")
        if (not isinstance(old,list) or row.get("bands")!=len(old)
                or not {normalized(n).replace(" ","") for n in old}<=keys):
            return reject("SIGNED_ROSTER_NOT_CONTAINED")
        diagnostic["outcome"] = "PROVEN_ROSTER"
        return names
    except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):
        return reject(diagnostic["outcome"] if diagnostic["outcome"] in
                      ("DOM_PARSE_REJECTED","VISIBLE_BLOCK_PARSE_REJECTED")
                      else "INVALID_PROGRAMME_INPUT")
