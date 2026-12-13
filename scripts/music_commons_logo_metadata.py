"""Commons file metadata qualification for the shared visual encyclopedia.

Inputs are raw formatversion=2 imageinfo responses independently obtained
by a trusted caller from Commons. No fetching, decoding, HTML rendering,
rights grant or proof of a real artist logo. The result is a private
metadata observation, not an accepted visual reference or a fetch plan.
"""
import datetime as dt
import hashlib
import re
from urllib.parse import urlsplit,unquote

from scripts import music_visual_encyclopedia as visual
from scripts import concert_artist_scope_contract as scope

SCHEMA="grossesondes.music.commons-logo-metadata.v1"
MAX_BYTES=6*1024*1024
MAX_SIDE=6000
MAX_PIXELS=12000000
MIMES={".svg":"image/svg+xml",".png":"image/png",".jpg":"image/jpeg",
       ".jpeg":"image/jpeg",".webp":"image/webp"}
LICENSES={
    "cc0":("CC0","https://creativecommons.org/publicdomain/zero/1.0/"),
    **{f"cc-by-{v}":(f"CC BY {v}",f"https://creativecommons.org/licenses/by/{v}/")
       for v in ("2.0","2.5","3.0","4.0")},
    **{f"cc-by-sa-{v}":(f"CC BY-SA {v}",f"https://creativecommons.org/licenses/by-sa/{v}/")
       for v in ("2.0","2.5","3.0","4.0")},
}
FLAGS={"imageDownloaded":False,"visualReferenceVerified":False,
       "analysisRightsVerified":False,"displayRightsVerified":False,
       "eventPublicationAllowed":False}


def require(ok):
    if not ok:
        raise ValueError("commons_metadata_held")


def original_url(value,name):
    # Only the canonical original on the fixed Commons upload host.
    # No redirect, thumb, archive, query, credentials or arbitrary host.
    require(type(value) is str and 0<len(value)<=2048)
    url=urlsplit(value)
    require(url.scheme=="https" and url.netloc=="upload.wikimedia.org"
            and not url.query and not url.fragment)
    encoded=name.replace(" ","_")
    digest=hashlib.md5(encoded.encode("utf-8"),usedforsecurity=False).hexdigest()
    prefix="/wikipedia/commons/"+digest[0]+"/"+digest[:2]+"/"
    require(url.path.startswith(prefix) and
            unquote(url.path[len(prefix):],errors="strict")==encoded
            and "/" not in url.path[len(prefix):])
    return value


def metadata_text(metadata,key,limit=200):
    value=metadata.get(key)
    if value is None:
        return None
    require(type(value) is dict and type(value.get("value")) is str
            and len(value["value"])<=limit)
    return value["value"].strip()


def license_review(meta):
    require(type(meta) is dict and len(meta)<=100)
    code=metadata_text(meta,"License")
    short=metadata_text(meta,"LicenseShortName")
    url=metadata_text(meta,"LicenseUrl",500)
    restrictions=metadata_text(meta,"Restrictions",4000)
    copyrighted=metadata_text(meta,"Copyrighted")
    # Artist/Credit often contain HTML. Never render or persist them here.
    attribution=metadata_text(meta,"Artist",16000)
    credit=metadata_text(meta,"Credit",16000)
    permission=metadata_text(meta,"Permission",16000)
    # Commons' declared licence is evidence for later review only.
    expected=LICENSES.get(code)
    classification="license_review_required"
    recognized=None
    if expected and short==expected[0] and url in {expected[1],expected[1].removesuffix("/")}:
        recognized=code
        if not restrictions and copyrighted in {"True","False"} and attribution:
            classification="recognized_license_candidate"
    # Public domain, trademark, noncommercial, multiple licences,
    # missing/contradictory claims and unknown formats remain review.
    if restrictions:
        classification="additional_restrictions_review"
    return {"licenseStatus":classification,"recognizedLicense":recognized,
            "attributionMetadataPresent":bool(attribution),
            "creditMetadataPresent":bool(credit),
            "permissionMetadataPresent":bool(permission),
            "restrictionsDeclared":bool(restrictions)}


def qualify(state,response,*,identity_key,name,index,today):
    visual.validate(state)
    require(type(today) is dt.date and type(name) is str and visual.filename(name)==name
            and type(identity_key) is str)
    artist=state["artists"].get(identity_key)
    require(type(artist) is dict and name in artist["files"]
            and name not in artist["withdrawnFiles"]
            and visual.date(artist["lastObserved"])<=today)
    hint=index.lookup(artist["name"])
    require(hint["status"]=="accepted_identity_candidate" and
            hint["identityKey"]==identity_key and
            hint["requiresIndependentEventIdentity"] is True and
            hint["eventPublicationAllowed"] is False)
    require(type(response) is dict and not any(k in response for k in
                ("error","errors","warnings","continue")))
    query=response.get("query")
    require(type(query) is dict and "redirects" not in query)
    normalized=query.get("normalized",[])
    require(type(normalized) is list and len(normalized)<=1)
    if normalized:
        row=normalized[0]
        require(type(row) is dict and row.get("to")=="File:"+name and
                row.get("from") in {"File:"+name,"File:"+name.replace(" ","_")})
    pages=query.get("pages")
    require(type(pages) is list and len(pages)==1)
    page=pages[0]
    require(type(page) is dict and not any(k in page for k in
                ("missing","invalid","redirect","imagerepositorymissing"))
            and page.get("ns")==6 and page.get("title")=="File:"+name
            and page.get("imagerepository")=="local"
            and type(page.get("pageid")) is int and page["pageid"]>0)
    info=page.get("imageinfo")
    require(type(info) is list and len(info)==1 and type(info[0]) is dict)
    item=info[0]
    require(not any(k in item for k in ("filehidden","suppressed","badfile"))
            and item.get("canonicaltitle")=="File:"+name)
    ext="."+name.rsplit(".",1)[-1].lower()
    require(item.get("mime")==MIMES.get(ext) and ext in MIMES
            and item.get("mediatype")==("DRAWING" if ext==".svg" else "BITMAP"))
    size,width,height=(item.get(k) for k in ("size","width","height"))
    require(all(type(v) is int for v in (size,width,height)) and
            0<size<=MAX_BYTES and 0<width<=MAX_SIDE and 0<height<=MAX_SIDE
            and width*height<=MAX_PIXELS)
    sha1=item.get("sha1")
    require(type(sha1) is str and bool(re.fullmatch(r"[0-9a-f]{40}",sha1)))
    stamp=item.get("timestamp")
    require(type(stamp) is str and bool(re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z",stamp))
            and dt.datetime.fromisoformat(stamp.replace("Z","+00:00")).date()<=today)
    url=original_url(item.get("url"),name)
    require(type(item.get("extmetadata")) is dict)
    rights=license_review(item["extmetadata"])
    return {"schema":SCHEMA,"identityKey":identity_key,
            "wikidataId":artist["wikidataId"],"wikidataRevision":artist["revision"],
            "fileName":name,"commonsPageId":page["pageid"],"fileTimestamp":stamp,
            "declaredSha1":sha1,"declaredBytes":size,"width":width,"height":height,
            "mime":item["mime"],"originalUrl":url,"observedOn":today.isoformat(),
            "vectorReviewRequired":ext==".svg",**rights,**FLAGS}
