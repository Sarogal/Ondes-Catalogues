"""Offline reader of the edition-specific Wacken ticket announcement.

The observed page contains a text list and three headliner image-alt grids.
No image is fetched or treated as a logo. No stable artist ID is invented.
The page may be incomplete, and neither edition nor performance is certified.
"""
import hashlib
from datetime import date
from html.parser import HTMLParser

from automation.concerts.festival_music_encyclopedia import name_key
from scripts.music_wacken_lineup_preview import MAX_ROWS, MAX_BYTES

SOURCE = "https://www.wacken.com/en/tickets-shop/tickets-2027/"
EDITION = 2027
SCHEMA = "grossesondes.music.wacken-ticket-preview.v1"
GRIDS = {"woa-img-row": 4, "woa-img-grid-5": 5, "woa-img-grid-6": 6}
ROW_FIELDS = {"label", "nameKey", "requiresIdentityReview", "observedIn"}


def require(condition):
    if not condition:
        raise ValueError("Invalid Wacken ticket announcement structure")


def label_row(label, section):
    label = " ".join(label.split())
    require(0 < len(label) <= 160 and bool(name_key(label))
            and "·" not in label and not any(ord(ch) < 32 or ord(ch) == 127 for ch in label))
    return {"label": label, "nameKey": name_key(label),
            "requiresIdentityReview": True, "observedIn": section}


class _Announcement(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.page_tag = None
        self.page_depth = 0
        self.pages = 0
        self.title = []
        self.in_title = False
        self.titles = 0
        self.kind = None
        self.stack = []
        self.seen = set()
        self.rows = []
        self.pending = None
        self.count = 0

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        cls = set((values.get("class") or "").split())
        if tag == "title":
            self.titles += 1
            self.in_title = True
        if values.get("id") == "page-content":
            require(self.page_depth == 0 and tag in ("div", "main", "section"))
            self.pages += 1
            self.page_tag, self.page_depth = tag, 1
            return
        if not self.page_depth:
            return
        if tag == self.page_tag:
            self.page_depth += 1
        if self.kind is None:
            matched = cls & set(GRIDS)
            if tag == "h2" and "woa-bandlist" in cls:
                self.kind = "bandlist"
            elif matched:
                require(tag == "div" and len(matched) == 1)
                self.kind = next(iter(matched))
            else:
                return
            require(self.kind not in self.seen and len(values) == len(attrs))
            self.seen.add(self.kind)
            self.stack, self.count = [tag], 0
            return

        require(len(values) == len(attrs))
        if self.kind == "bandlist":
            if len(self.stack) == 1:
                require(tag == "span" and cls in ({"band"}, {"band-break"}))
                self.pending = [] if cls == {"band"} else None
            else:
                require(len(self.stack) == 2 and self.pending is not None
                        and tag == "span" and cls == {"text-red"})
            self.stack.append(tag)
        else:
            if len(self.stack) == 1:
                require(tag == "figure" and self.kind + "__item" in cls)
                self.pending = None
                self.stack.append(tag)
            else:
                require(self.stack == ["div", "figure"] and tag == "img" and self.pending is None
                        and isinstance(values.get("alt"), str)
                        and isinstance(values.get("src"), str)
                        and values["src"].startswith("/fileadmin/images/general/themen/Bilder2027/woa_27_bandlogos"))
                self.pending = label_row(values["alt"], "headliner_alt")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag != "img":
            self.handle_endtag(tag)

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)
        if self.kind == "bandlist" and self.pending is not None and len(self.stack) >= 2:
            self.pending.append(data)
        elif self.kind is not None:
            require(not data.strip())

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if not self.page_depth:
            return
        if self.kind is not None:
            require(bool(self.stack) and self.stack[-1] == tag)
            if len(self.stack) == 2:
                if self.kind == "bandlist":
                    if self.pending is not None:
                        name = "".join(self.pending).strip()
                        if name.endswith("·"):
                            name = name[:-1].rstrip()
                        self.rows.append(label_row(name, "band_text"))
                        self.count += 1
                else:
                    require(self.pending is not None)
                    self.rows.append(self.pending)
                    self.count += 1
                self.pending = None
                require(len(self.rows) <= MAX_ROWS)
            self.stack.pop()
            if not self.stack:
                require(self.count > 0 if self.kind == "bandlist"
                        else self.count == GRIDS[self.kind])
                self.kind = None
        if tag == self.page_tag:
            self.page_depth -= 1


def preview(source, edition, observed_on, today, document):
    require(source == SOURCE and type(edition) is int and edition == EDITION
            and type(today) is date and type(observed_on) is date and observed_on <= today
            and 1990 <= edition <= today.year+2
            and type(document) is bytes and 0 < len(document) <= MAX_BYTES)
    parser = _Announcement()
    parser.feed(document.decode("utf-8", errors="strict"))
    parser.close()
    title = " ".join("".join(parser.title).split())
    require(parser.pages == parser.titles == 1 and not parser.page_depth
            and parser.kind is None and parser.seen == {"bandlist", *GRIDS}
            and "Tickets 2027" in title and "Wacken Open Air" in title)
    rows = parser.rows
    require(len({r["nameKey"] for r in rows}) == len(rows))
    return {"schema": SCHEMA, "source": SOURCE, "slug": "wacken-open-air",
            "declaredEdition": edition, "editionVerified": False,
            "observedOn": observed_on.isoformat(),
            "documentSha256": hashlib.sha256(document).hexdigest(),
            "labelsVerifiedAgainstDocument": True, "sourceAuthenticated": False,
            "coverage": "unknown", "performanceVerified": False,
            "publicationAllowed": False, "approvalsProposed": 0, "rows": rows}
