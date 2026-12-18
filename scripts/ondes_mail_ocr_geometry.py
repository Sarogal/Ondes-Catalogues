"""Transient OCR geometry review; never reconstruct an event from proximity."""
import json
import re
import unicodedata

from scripts import ondes_mail_content as content
from scripts import ondes_mail_event_blocks as blocks

SCHEMA="ondes.mail.ocr-geometry.v1"
MAX_WORDS=1500
MAX_SIDE=6000
MAX_BYTES=100000
MIN_CONFIDENCE=60
PAIR_CONFIDENCE=85
PAIR=re.compile(r"Date\s*:\s*([^|]+)\|\s*Artistes?\s*:\s*([^|]+)",re.I)


def require(ok):
    if not ok:
        raise ValueError("ocr_geometry_held")


def unique_object(pairs):
    result={}
    for k,v in pairs:
        require(k not in result)
        result[k]=v
    return result


def decode(raw):
    require(isinstance(raw,str) and 0<len(raw.encode("utf-8"))<=MAX_BYTES)
    return json.loads(raw,object_pairs_hook=unique_object)


def validated(value):
    require(type(value) is dict and set(value)=={"schema","width","height","words"}
            and value["schema"]==SCHEMA)
    width,height=value["width"],value["height"]
    require(type(width) is int and type(height) is int and
            0<width<=MAX_SIDE and 0<height<=MAX_SIDE and width*height<=12000000)
    words=value["words"]
    require(type(words) is list and 0<len(words)<=MAX_WORDS)
    seen=set()
    for word in words:
        require(type(word) is dict and set(word)=={"text","confidence","box","review_only"}
                and word["review_only"] is True)
        text,conf,box=word["text"],word["confidence"],word["box"]
        require(type(text) is str and 0<len(text)<=200 and text==text.strip()
                and not any(unicodedata.category(c) in {"Cc","Cf","Cs"} for c in text))
        require(type(conf) in (int,float) and MIN_CONFIDENCE<=conf<=100)
        require(type(box) is list and len(box)==4 and all(type(v) is int for v in box))
        x,y,w,h=box
        require(x>=0 and y>=0 and w>0 and h>0 and x+w<=width and y+h<=height)
        require(tuple(box) not in seen)
        seen.add(tuple(box))
    return words


def vertical(a,b):
    _,y,_,h=a["box"]
    _,z,_,j=b["box"]
    return max(0,min(y+h,z+j)-max(y,z))


def lines(words):
    """Conservative grouping: every word must align with every other word.
    Ambiguous overlap is held, not resolved by nearest-neighbor guessing."""
    groups=[]
    for word in sorted(words,key=lambda w:(w["box"][1],w["box"][0])):
        matches=[]
        for g in groups:
            if any(vertical(word,other)>0 for other in g):
                require(all(vertical(word,other)*2>=max(word["box"][3],other["box"][3])
                            for other in g))
                matches.append(g)
        require(len(matches)<=1)
        if matches:
            matches[0].append(word)
        else:
            groups.append([word])
    segments=[]
    for g in groups:
        current=[]
        for word in sorted(g,key=lambda w:w["box"][0]):
            if current:
                x,y,w,h=current[-1]["box"]
                a,b,c,d=word["box"]
                require(a>=x+w)
                # A wide whitespace gap separates columns; never copy values
                # or join tokens across it. Threshold is provisional.
                if a-(x+w)>2*min(h,d):
                    segments.append(current)
                    current=[]
            current.append(word)
        if current:
            segments.append(current)
    return segments


def analyze(value,app):
    """Private transient text for safety scanning; aggregate review metrics only.
    No name, date-to-artist pair or geometry leaves the document analyzer."""
    words=validated(value)
    segments=lines(words)
    strings=[" ".join(w["text"] for w in segment) for segment in segments]
    original=" ".join(w["text"] for w in words)
    # Scan both orders, including concatenation across segment boundaries,
    # for restrictions. Never use the concatenation to infer a pair.
    safety=original+"\n"+" ".join(strings)
    if blocks.PERSONAL.search(safety):
        raise blocks.Held("personal_contact_risk")
    count=0
    pairs=set()
    for segment,line in zip(segments,strings):
        match=PAIR.fullmatch(line)
        if (app!="grossesondes" or not match or
                any(w["confidence"]<PAIR_CONFIDENCE for w in segment)):
            continue
        try:
            day=blocks.day(match[1].strip())
            names=[blocks.field_text(n.strip()) for n in re.split(r";| \+ ",match[2])]
            require(0<len(names)<=blocks.MAX_NAMES and
                    len({content.folded(n) for n in names})==len(names))
        except (ValueError,TypeError):
            continue
        pairs.add((day,tuple(sorted(content.folded(n) for n in names))))
    count=len(pairs)
    return {"safetyText":safety,"segments":strings,"wordCount":len(words),
            "segmentCount":len(segments),"explicitPairReviewCount":count}
