"""Restrictive XML package gate for offline spreadsheet research.

No workbook calculation, URL fetching, disk extraction or event claims.
A successful gate is not proof of safe native parsing or valid sheet data.
Only the exact immutable bytes passed to ZIP preflight may be inspected.
"""
import datetime as dt
import hashlib
import io
import json
import posixpath
import re
import struct
import zipfile
import zlib
from xml.parsers import expat
from xml.etree import ElementTree as ET

from scripts import ondes_mail_spreadsheet_zip as envelope

MAX_DEPTH=40
MAX_ELEMENTS=100_000
MAX_ATTRS=32
MAX_ATTR_LENGTH=4096
MAX_NAMESPACES=512
S="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P="http://schemas.openxmlformats.org/package/2006/relationships"
C="http://schemas.openxmlformats.org/package/2006/content-types"
A="http://schemas.openxmlformats.org/drawingml/2006/main"
CORE="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
APP="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
DC="http://purl.org/dc/elements/1.1/"
DCT="http://purl.org/dc/terms/"
XSI="http://www.w3.org/2001/XMLSchema-instance"
XML="http://www.w3.org/XML/1998/namespace"
VT="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"
LO="http://schemas.libreoffice.org/"
LO_CALC_URI="{7626C862-2A13-11E5-B345-FEFF819CDC9F}"
LO_CALC_PATH=(S+"|workbook",S+"|extLst",S+"|ext",LO+"|extCalcPr")
O="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
T="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
M="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"
ODF_NAMESPACES={O,T,M,DC,XML}|{
    "urn:oasis:names:tc:opendocument:xmlns:"+n+":1.0"
    for n in ("text","style","number","meta","xsl-fo-compatible","svg-compatible")}
# ODF number namespace uses the datastyle prefix in its URI.
ODF_NAMESPACES.add("urn:oasis:names:tc:opendocument:xmlns:datastyle:1.0")
XLSX_NAMESPACES={S,R,P,C,A,CORE,APP,DC,DCT,XSI,XML,VT}
BASE="application/vnd.openxmlformats-officedocument."
SHEET="application/vnd.openxmlformats-officedocument.spreadsheetml."
PACKAGE="application/vnd.openxmlformats-package."
# Part category, required root, exact content type.
PARTS={
    "[Content_Types].xml":("types",C+"|Types",None),
    "_rels/.rels":("root_rels",P+"|Relationships",PACKAGE+"relationships+xml"),
    "xl/workbook.xml":("workbook",S+"|workbook",SHEET+"sheet.main+xml"),
    "xl/_rels/workbook.xml.rels":("workbook_rels",P+"|Relationships",PACKAGE+"relationships+xml"),
    "xl/styles.xml":("styles",S+"|styleSheet",SHEET+"styles+xml"),
    "xl/sharedStrings.xml":("sharedStrings",S+"|sst",SHEET+"sharedStrings+xml"),
    "xl/theme/theme1.xml":("theme",A+"|theme",BASE+"theme+xml"),
    "docProps/core.xml":("core",CORE+"|coreProperties",PACKAGE+"core-properties+xml"),
    "docProps/app.xml":("app",APP+"|Properties",BASE+"extended-properties+xml"),
}
CONFIG="urn:oasis:names:tc:opendocument:xmlns:config:1.0"
CALCEXT="urn:org:documentfoundation:names:experimental:calc:xmlns:calcext:1.0"
RDF="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
RDF_PKG="http://docs.oasis-open.org/ns/office/1.2/meta/pkg#"
RDF_ODF="http://docs.oasis-open.org/ns/office/1.2/meta/odf#"
ODF_PARTS={"content.xml":O+"|document-content","styles.xml":O+"|document-styles",
           "meta.xml":O+"|document-meta","META-INF/manifest.xml":M+"|manifest",
           "manifest.rdf":RDF+"|RDF","settings.xml":O+"|document-settings"}
BLOCK_TAGS={
    "f","formula","definedname","definednames","externalreference","externalreferences",
    "externalbook","externaldata","externallink","hyperlink","hyperlinks","dde",
    "ddelink","olelink","oleobject","oleobjects","control","controls","drawing",
    "legacydrawing","legacydrawinghf","picture","webpublishitems","webpublishitem",
    "connections","querytable","pivotcache","pivotcaches","pivottable",
    "conditionalformatting","datavalidations","datavalidation","extlst","ext",
    "script","scripts","event-listener","event-listeners","table-source",
    "cell-range-source","dde-link","dde-links","database-range","database-ranges",
    "data-pilot-table","data-pilot-tables","object","object-ole","image",
    "plugin","applet","floating-frame","a","encryption-data","algorithm",
    "key-derivation","start-key-generation","binary-data","named-expressions",
    "named-expression","named-range","tracked-changes","change-track-table-cell",
}
BLOCK_ATTRS={"formula","href","src","source","target-frame-name","macro-name",
             "script","onload","onclick","codebase","data-source","external-source",
             "schemalocation","nonamespaceschemalocation"}


class Held(ValueError):
    """Fixed diagnostic only."""


def require(ok,reason="spreadsheet_xml_structure"):
    if not ok:
        raise Held(reason)


def xlsx_part(path):
    if path in PARTS:
        return PARTS[path]
    if re.fullmatch(r"xl/worksheets/sheet[1-9][0-9]{0,3}\.xml",path):
        return ("worksheet",S+"|worksheet",SHEET+"worksheet+xml")
    raise Held("spreadsheet_xml_member")


def reject(*args):
    raise Held("spreadsheet_xml_active")


def local(name):
    return name.rsplit("|",1)[-1].casefold()


def namespace(name):
    return name.rsplit("|",1)[0] if "|" in name else ""


def parse_xml(raw,root,namespaces,budget,metadata=False):
    """Streaming Expat checks, with no DOM, DTD, entity or PI processing."""
    raw.decode("utf-8-sig",errors="strict")
    require(b"\x00" not in raw,"spreadsheet_xml_encoding")
    parser=expat.ParserCreate(encoding="UTF-8",namespace_separator="|")
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    for attr in ("StartDoctypeDeclHandler","EntityDeclHandler","UnparsedEntityDeclHandler",
                 "NotationDeclHandler","ExternalEntityRefHandler","ProcessingInstructionHandler",
                 "SkippedEntityHandler"):
        setattr(parser,attr,reject)
    depth=0
    children=[]
    root_attrs=None
    empty_workbook_tags={S+"|definedNames",S+"|workbookProtection"}
    seen_empty=set()
    empty_ods_paths={
        (O+"|document-content",O+"|scripts"),
        (O+"|document-content",O+"|body",O+"|spreadsheet",T+"|named-expressions"),
    }
    empty_depth=None
    stack=[]
    lo_seen=set()
    def xml_decl(version,encoding,standalone):
        require(version=="1.0" and (encoding is None or encoding.lower()=="utf-8"),
                "spreadsheet_xml_encoding")
    def ns_start(prefix,uri):
        budget["namespaces"]+=1
        require(budget["namespaces"]<=MAX_NAMESPACES,"spreadsheet_xml_limit")
        # Unused declarations are harmless; actual expanded names are checked.
    def start(name,attrs):
        nonlocal depth,root_attrs,empty_depth
        depth+=1
        budget["elements"]+=1
        require(depth<=MAX_DEPTH and budget["elements"]<=MAX_ELEMENTS and
                len(attrs)<=MAX_ATTRS and all(len(v)<=MAX_ATTR_LENGTH for v in attrs.values()),
                "spreadsheet_xml_limit")
        require(empty_depth is None,"spreadsheet_xml_active")
        # openpyxl writes empty placeholders for these workbook elements.
        # Only the exact empty, attribute-free direct child is allowed.
        path=tuple(stack)+(name,)
        # LibreOffice's exact reference-syntax extension is passive here:
        # no evaluator consumes it. Reject any other extension payload,
        # additional siblings, repeated nodes, attributes or nonblank text.
        if (S+"|extLst") in path:
            require(root==S+"|workbook" and
                    path==LO_CALC_PATH[:len(path)] and len(path) in {2,3,4}
                    and path not in lo_seen,"spreadsheet_xml_active")
            expected=({},{"uri":LO_CALC_URI},{"stringRefSyntax":"CalcA1"})[len(path)-2]
            require(attrs==expected,"spreadsheet_xml_active")
            lo_seen.add(path)
            if len(path)==4:
                empty_depth=depth
        elif name in {O+"|scripts",T+"|named-expressions"}:
            require(root==O+"|document-content" and path in empty_ods_paths and
                    not attrs and path not in seen_empty,"spreadsheet_xml_active")
            seen_empty.add(path)
            empty_depth=depth
        elif name in empty_workbook_tags:
            require(root==S+"|workbook" and depth==2 and not attrs and
                    name not in seen_empty,"spreadsheet_xml_active")
            seen_empty.add(name)
            empty_depth=depth
        else:
            require(namespace(name) in namespaces and local(name) not in BLOCK_TAGS and
                    local(name)!="workbookprotection","spreadsheet_xml_active")
        # DrawingML's font/@script is a four-letter writing-system code,
        # not executable script. Permit only the exact leaf in a theme's
        # major/minor font scheme. Do not relax the general attribute block.
        font_script=(root==A+"|theme" and name==A+"|font" and
                     tuple(stack) in (
                         (A+"|theme",A+"|themeElements",A+"|fontScheme",A+"|majorFont"),
                         (A+"|theme",A+"|themeElements",A+"|fontScheme",A+"|minorFont")) and
                     set(attrs)=={"script","typeface"} and
                     bool(re.fullmatch(r"[A-Z][a-z]{3}",attrs["script"])) and
                     0<len(attrs["typeface"])<=128)
        if font_script:
            empty_depth=depth
        for key in attrs:
            # Calc repeats the stored type on ordinary table cells.
            # Do not admit its namespace or any other extension attribute.
            calc_type=(key==CALCEXT+"|value-type" and
                       path==(O+"|document-content",O+"|body",O+"|spreadsheet",
                              T+"|table",T+"|table-row",T+"|table-cell") and
                       attrs[key]==attrs.get(O+"|value-type") and
                       attrs[key] in {"string","date"})
            require((namespace(key) in namespaces|{""} or calc_type) and
                    (local(key) not in BLOCK_ATTRS or (key=="script" and font_script)),
                    "spreadsheet_xml_active")
        stack.append(name)
        if depth==1:
            require(name==root)
            root_attrs=dict(attrs)
        elif metadata:
            require(depth==2)
            children.append((name,dict(attrs)))
    def end(name):
        nonlocal depth,empty_depth
        if empty_depth==depth:
            empty_depth=None
        stack.pop()
        depth-=1
    def chars(value):
        if (S+"|extLst") in stack:
            require(not value.strip(),"spreadsheet_xml_active")
        if empty_depth is not None:
            require(not value.strip(),"spreadsheet_xml_active")
        if metadata:
            require(not value.strip())
    parser.XmlDeclHandler=xml_decl
    parser.StartNamespaceDeclHandler=ns_start
    parser.StartElementHandler=start
    parser.EndElementHandler=end
    parser.CharacterDataHandler=chars
    parser.Parse(raw,True)
    require(root_attrs is not None and depth==0)
    require(not lo_seen or lo_seen=={LO_CALC_PATH[:n] for n in (2,3,4)},
            "spreadsheet_xml_active")
    return root_attrs,children


def type_gate(nodes,parts):
    defaults={}
    overrides={}
    for name,attrs in nodes:
        if name==C+"|Default":
            require(set(attrs)=={"Extension","ContentType"})
            ext=attrs["Extension"]
            # LibreOffice advertises image defaults even for a workbook
            # with no images. The part allowlist is unchanged.
            allowed={"xml":{"application/xml","text/xml"},
                     "rels":{PACKAGE+"relationships+xml"},
                     "png":{"image/png"},"jpeg":{"image/jpeg"}}
            require(ext not in defaults and ext in allowed and
                    attrs["ContentType"] in allowed[ext])
            defaults[ext]=attrs["ContentType"]
        else:
            require(name==C+"|Override" and set(attrs)=={"PartName","ContentType"})
            path=attrs["PartName"]
            require(path.startswith("/") and path[1:] in parts and path[1:] not in overrides)
            require(parts[path[1:]][2] is not None and attrs["ContentType"]==parts[path[1:]][2],
                    "spreadsheet_xml_content_type")
            overrides[path[1:]]=attrs["ContentType"]
    for path,(_,_,mime) in parts.items():
        if mime is not None:
            require(overrides.get(path,defaults.get(path.rsplit(".",1)[-1]))==mime,
                    "spreadsheet_xml_content_type")


def relationship_gate(nodes,source,parts):
    ids=set()
    targets=set()
    for name,attrs in nodes:
        require(name==P+"|Relationship" and
                set(attrs) in ({"Id","Type","Target"},{"Id","Type","Target","TargetMode"}))
        require(attrs.get("TargetMode","Internal")=="Internal","spreadsheet_xml_external")
        ident=attrs["Id"]
        target=attrs["Target"]
        require(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,127}",ident) and ident not in ids)
        require(re.fullmatch(r"/?[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*",target) and
                all(x not in {".",".."} for x in target.lstrip("/").split("/")),
                "spreadsheet_xml_external")
        path=target[1:] if target.startswith("/") else posixpath.join(
            "" if source=="root_rels" else "xl",target)
        require(path in parts and path not in targets)
        category=parts[path][0]
        if source=="root_rels":
            expected={"workbook":R+"/officeDocument","core":P+"/metadata/core-properties",
                      "app":R+"/extended-properties"}.get(category)
        else:
            expected=R+"/"+category if category in {"worksheet","styles","sharedStrings","theme"} else None
        # LibreOffice 25.2.3.2 emits this legacy/noncanonical URI for
        # core properties. It identifies an already allowlisted passive
        # part, never an address to resolve or fetch. No general URI
        # normalization, case folding, or alternate target is permitted.
        lo_core=(source=="root_rels" and path=="docProps/core.xml" and
                 category=="core" and attrs["Type"]==
                 "http://schemas.openxmlformats.org/officedocument/2006/relationships/metadata/core-properties")
        require(expected is not None and (attrs["Type"]==expected or lo_core),
                "spreadsheet_xml_relationship")
        ids.add(ident)
        targets.add(path)
    expected={p for p,(category,_,_) in parts.items()
              if category in ({"workbook","core","app"} if source=="root_rels" else
                              {"worksheet","styles","sharedStrings","theme"})}
    require(targets==expected and bool(targets),"spreadsheet_xml_relationship")
    return len(ids)


def rdf_gate(raw,names,budget):
    """Recognize the five observed passive statements; never resolve RDF."""
    require({"styles.xml","content.xml"}<=names and len(raw)<=8192,
            "spreadsheet_xml_rdf")
    # Same streaming limits, encoding and active-content rejection as XML.
    parse_xml(raw,RDF+"|RDF",{RDF,RDF_PKG},budget)
    root=ET.fromstring(raw)
    r="{"+RDF+"}"
    pkg="{"+RDF_PKG+"}"
    expected={
        ("styles.xml",r+"type",RDF_ODF+"StylesFile"),
        ("",pkg+"hasPart","styles.xml"),
        ("content.xml",r+"type",RDF_ODF+"ContentFile"),
        ("",pkg+"hasPart","content.xml"),
        ("",r+"type",RDF_PKG+"Document"),
    }
    require(root.tag==r+"RDF" and not root.attrib and len(root)==len(expected)
            and not (root.text or "").strip(),"spreadsheet_xml_rdf")
    actual=set()
    for node in root:
        require(node.tag==r+"Description" and set(node.attrib)=={r+"about"}
                and len(node)==1 and not (node.text or "").strip()
                and not (node.tail or "").strip(),"spreadsheet_xml_rdf")
        child=node[0]
        require(set(child.attrib)=={r+"resource"} and len(child)==0
                and not (child.text or "").strip() and not (child.tail or "").strip(),
                "spreadsheet_xml_rdf")
        statement=(node.attrib[r+"about"],child.tag,child.attrib[r+"resource"])
        require(statement in expected and statement not in actual,"spreadsheet_xml_rdf")
        actual.add(statement)
    require(actual==expected,"spreadsheet_xml_rdf")


# Observed LibreOffice 25.2.3.2 single-sheet export defaults.
# These values are recognized as metadata, never applied. No office engine
# or script runtime is invoked, even for AutoCalculate/UpdateFromTemplate.
ODS_CONFIG_DEFAULTS={
    "AllowPrintJobCancel":("boolean","true"),
    "ApplyUserData":("boolean","true"),
    "AutoCalculate":("boolean","true"),
    "CharacterCompressionType":("short","0"),
    "EmbedAsianScriptFonts":("boolean","true"),
    "EmbedComplexScriptFonts":("boolean","true"),
    "EmbedFonts":("boolean","false"),
    "EmbedLatinScriptFonts":("boolean","true"),
    "EmbedOnlyUsedFonts":("boolean","false"),
    "GridColor":("int","12632256"),
    "HasColumnRowHeaders":("boolean","true"),
    "HasSheetTabs":("boolean","true"),
    "ImagePreferredDPI":("int","0"),
    "IsDocumentShared":("boolean","false"),
    "IsKernAsianPunctuation":("boolean","false"),
    "IsOutlineSymbolsSet":("boolean","true"),
    "IsRasterAxisSynchronized":("boolean","true"),
    "IsSnapToRaster":("boolean","false"),
    "LinkUpdateMode":("short","3"),
    "LoadReadonly":("boolean","false"),
    "PrinterName":("string",""),
    "PrinterPaperFromSetup":("boolean","false"),
    "PrinterSetup":("base64Binary",""),
    "RasterIsVisible":("boolean","false"),
    "RasterResolutionX":("int","1270"),
    "RasterResolutionY":("int","1270"),
    "RasterSubdivisionX":("int","1"),
    "RasterSubdivisionY":("int","1"),
    "SaveThumbnail":("boolean","true"),
    "SaveVersionOnClose":("boolean","false"),
    "ShowFormulasMarks":("boolean","false"),
    "ShowGrid":("boolean","true"),
    "ShowNoteAuthor":("boolean","true"),
    "ShowNotes":("boolean","true"),
    "ShowPageBreaks":("boolean","true"),
    "ShowZeroValues":("boolean","true"),
    "UpdateFromTemplate":("boolean","true"),
}


def settings_gate(raw,content,budget):
    """Validate an exact passive settings profile; never apply settings."""
    reason="spreadsheet_xml_settings"
    require(len(raw)<=16384,reason)
    parse_xml(raw,O+"|document-settings",{O,CONFIG},budget)
    root=ET.fromstring(raw)
    o="{"+O+"}"
    c="{"+CONFIG+"}"
    t="{"+T+"}"
    def shape(node,tag,attrs):
        require(node.tag==tag and node.attrib==attrs and
                not (node.text or "").strip() and not (node.tail or "").strip(),reason)
    def item(node):
        require(node.tag==c+"config-item" and
                set(node.attrib)=={c+"name",c+"type"} and len(node)==0 and
                not (node.tail or "").strip(),reason)
        return node.attrib[c+"name"],(node.attrib[c+"type"],node.text or "")
    shape(root,o+"document-settings",{o+"version":"1.4"})
    require(len(root)==1,reason)
    settings=root[0]
    shape(settings,o+"settings",{})
    require(len(settings)==2,reason)
    groups={}
    for group in settings:
        name=group.get(c+"name")
        require(name in {"ooo:view-settings","ooo:configuration-settings"} and
                name not in groups,reason)
        shape(group,c+"config-item-set",{c+"name":name})
        groups[name]=group
    views={}
    for node in groups["ooo:view-settings"]:
        name,value=item(node)
        require(name in {"VisibleAreaTop","VisibleAreaLeft","VisibleAreaWidth","VisibleAreaHeight"}
                and name not in views and value[0]=="int" and
                re.fullmatch(r"0|[1-9][0-9]{0,5}",value[1]),reason)
        views[name]=int(value[1])
    require(set(views)=={"VisibleAreaTop","VisibleAreaLeft","VisibleAreaWidth","VisibleAreaHeight"}
            and views["VisibleAreaTop"]==views["VisibleAreaLeft"]==0 and
            0<views["VisibleAreaWidth"]<=100000 and 0<views["VisibleAreaHeight"]<=100000,reason)
    observed={}
    code_map=None
    for node in groups["ooo:configuration-settings"]:
        if node.tag==c+"config-item-map-named":
            require(code_map is None,reason)
            shape(node,c+"config-item-map-named",{c+"name":"ScriptConfiguration"})
            code_map=node
        else:
            name,value=item(node)
            require(name in ODS_CONFIG_DEFAULTS and name not in observed and
                    value==ODS_CONFIG_DEFAULTS[name],reason)
            observed[name]=value
    require(observed==ODS_CONFIG_DEFAULTS and code_map is not None and
            len(code_map)==1,reason)
    # content.xml has already passed the streaming XML gate. The one code
    # name is an inert default, bound to the actual single sheet by name.
    document=ET.fromstring(content)
    sheets=document.findall("./"+o+"body/"+o+"spreadsheet/"+t+"table")
    require(len(sheets)==1,reason)
    sheet_name=sheets[0].get(t+"name","")
    require(re.fullmatch(r"[A-Za-z0-9 _-]{1,64}",sheet_name) and sheet_name.strip(),reason)
    entry=code_map[0]
    shape(entry,c+"config-item-map-entry",{c+"name":sheet_name})
    require(len(entry)==1 and item(entry[0])==("CodeName",("string","Sheet1")),reason)


ODS_THUMBNAIL="Thumbnails/thumbnail.png"


def thumbnail_gate(raw):
    """Bounded validation of an ignored preview, not a document image reader."""
    reason="spreadsheet_xml_thumbnail"
    require(type(raw) is bytes and 8<len(raw)<=131072 and
            raw[:8]==b"\x89PNG\r\n\x1a\n",reason)
    # Exact observed noninterlaced, 8-bit indexed profile. Calc can
    # split one compressed stream across consecutive 8192-byte IDAT
    # chunks. No new chunk types, metadata or multiple streams.
    cursor=8
    chunks={}

    def take(expected):
        nonlocal cursor
        require(cursor+12<=len(raw),reason)
        size,tag=struct.unpack_from(">I4s",raw,cursor)
        end=cursor+8+size
        require(tag==expected and end+4<=len(raw),reason)
        data=raw[cursor+8:end]
        crc=struct.unpack_from(">I",raw,end)[0]
        require(zlib.crc32(tag+data)&0xffffffff==crc,reason)
        cursor=end+4
        return data

    for expected in (b"IHDR",b"PLTE",b"pHYs"):
        chunks[expected]=take(expected)
    parts=[take(b"IDAT")]
    while raw[cursor+4:cursor+8]==b"IDAT":
        require(len(parts)<16 and len(parts[-1])==8192,reason)
        parts.append(take(b"IDAT"))
    require(all(parts) and (len(parts)==1 or len(parts[-1])<=8192),reason)
    chunks[b"IDAT"]=b"".join(parts)
    chunks[b"IEND"]=take(b"IEND")
    require(cursor==len(raw) and len(chunks[b"IHDR"])==13 and
            chunks[b"IEND"]==b"",reason)
    width,height,depth,color,compression,filtering,interlace=struct.unpack(
        ">IIBBBBB",chunks[b"IHDR"])
    require(1<=width<=512 and 1<=height<=512 and
            (depth,color,compression,filtering,interlace)==(8,3,0,0,0),reason)
    palette=chunks[b"PLTE"]
    require(3<=len(palette)<=768 and len(palette)%3==0,reason)
    require(chunks[b"pHYs"]==struct.pack(">IIB",2835,2835,1),reason)
    expected_bytes=height*(width+1)
    try:
        decoder=zlib.decompressobj()
        data=decoder.decompress(chunks[b"IDAT"],expected_bytes+1)
    except zlib.error:
        raise Held(reason) from None
    require(len(data)==expected_bytes and decoder.eof and
            not decoder.unconsumed_tail and not decoder.unused_data,reason)
    # The observed exporter uses filter 0 on each row. Reject other
    # filter modes instead of implementing a renderer or pixel predictor.
    colors=len(palette)//3
    for start in range(0,len(data),width+1):
        require(data[start]==0 and max(data[start+1:start+width+1])<colors,reason)


# LibreOffice 25.2.3.2, en-US default styles, generated from the
# synthetic programme CSV. This is a known-template fingerprint, NOT
# a general styles parser. Attribute order and namespace prefixes are
# immaterial; every expanded name, value, text, tail and child is bound.
ODS_STYLE_PROFILE="2687eb6e1f4dc4ad48a3d14ed244861afec3ad0d451183ed5a106f27b5d986e3"


def styles_gate(raw,budget):
    reason="spreadsheet_xml_styles"
    require(type(raw) is bytes and len(raw)<=32768 and b"<!--" not in raw,reason)
    draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
    loext="urn:org:documentfoundation:names:experimental:office:xmlns:loext:1.0"
    parse_xml(raw,O+"|document-styles",ODF_NAMESPACES|{draw,loext},budget)
    root=ET.fromstring(raw)
    # Preserve the existing empty metadata-only fixture profile.
    if not root.attrib and not len(root) and not (root.text or "").strip():
        return False
    text_ns="{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
    dates=list(root.iter(text_ns+"date"))
    require(len(dates)==1,reason)
    # The unused Report master page includes a volatile export date.
    # Require canonical, valid Gregorian date and the exact attribute.
    # Its location and every other part of the tree remain fingerprinted.
    date=dates[0].get(text_ns+"date-value","")
    require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",date),reason)
    try:
        require(dt.date.fromisoformat(date).isoformat()==date,reason)
    except ValueError:
        raise Held(reason) from None
    dates[0].set(text_ns+"date-value","2000-01-01")
    def tree(node):
        return [node.tag,sorted(node.attrib.items()),node.text or "",
                node.tail or "",[tree(child) for child in node]]
    canonical=json.dumps(tree(root),ensure_ascii=True,separators=(",",":")).encode("ascii")
    require(hashlib.sha256(canonical).hexdigest()==ODS_STYLE_PROFILE,reason)
    return True


def ods_metadata_gate(raw,document,budget):
    """Recognize only passive producer identification and verified counts."""
    reason="spreadsheet_xml_ods_metadata"
    o="{"+O+"}"
    t="{"+T+"}"
    meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0"
    m="{"+meta+"}"
    require(type(raw) is bytes and len(raw)<=4096 and b"<!--" not in raw
            and document.get(o+"version")=="1.4",reason)
    parse_xml(raw,O+"|document-meta",{O,meta},budget)
    root=ET.fromstring(raw)
    def shape(node,tag,attrs,count,text=""):
        require(node.tag==tag and node.attrib==attrs and len(node)==count
                and (node.text or "").strip()==text
                and not (node.tail or "").strip(),reason)
    shape(root,o+"document-meta",{o+"version":"1.4"},1)
    shape(root[0],o+"meta",{},2)
    sheets=document.findall("./"+o+"body/"+o+"spreadsheet/"+t+"table")
    # The validated 1.4 style graph has one physical cell per coordinate,
    # no repeats, covered cells or embedded objects.
    count=sum(len(row) for sheet in sheets for row in sheet
              if row.tag==t+"table-row")
    stats,generator=root[0]
    shape(stats,m+"document-statistic",{m+"table-count":str(len(sheets)),
          m+"cell-count":str(count),m+"object-count":"0"},0)
    shape(generator,m+"generator",{},0,
          "LibreOffice/25.2.3.2$Linux_X86_64 LibreOffice_project/520$Build-2")


def manifest_gate(nodes,names):
    directories=names&envelope.ODS_EMPTY_DIRECTORIES
    require(not directories or directories==envelope.ODS_EMPTY_DIRECTORIES,
            "spreadsheet_xml_manifest")
    paths=set()
    for name,attrs in nodes:
        require(name==M+"|file-entry" and set(attrs)<={M+"|full-path",M+"|media-type",M+"|version"}
                and {M+"|full-path",M+"|media-type"}<=set(attrs))
        path=attrs[M+"|full-path"]
        mime=attrs[M+"|media-type"]
        require(path not in paths)
        if path=="/":
            require(mime==envelope.ODS_MIME.decode("ascii"))
        elif path=="Configurations2/":
            require(directories==envelope.ODS_EMPTY_DIRECTORIES and
                    mime=="application/vnd.sun.xml.ui.configuration" and
                    set(attrs)=={M+"|full-path",M+"|media-type"},
                    "spreadsheet_xml_manifest")
        elif path==ODS_THUMBNAIL:
            require(path in names and mime=="image/png" and
                    set(attrs)=={M+"|full-path",M+"|media-type"},
                    "spreadsheet_xml_manifest")
        elif path=="manifest.rdf":
            require(path in names and mime=="application/rdf+xml" and
                    set(attrs)=={M+"|full-path",M+"|media-type"},
                    "spreadsheet_xml_manifest")
        else:
            require(path in names-{"mimetype","META-INF/manifest.xml"}-directories
                    and mime=="text/xml","spreadsheet_xml_manifest")
        paths.add(path)
    expected={"/"}|(names-{"mimetype","META-INF/manifest.xml"}-directories)
    if directories:
        expected.add("Configurations2/")
    require(paths==expected,"spreadsheet_xml_manifest")


def automatic_styles_gate(root,known_styles):
    """Check the narrow ODF 1.4 style graph, not the cell values."""
    reason="spreadsheet_xml_automatic_styles"
    o="{"+O+"}"
    t="{"+T+"}"
    s="{urn:oasis:names:tc:opendocument:xmlns:style:1.0}"
    n="{urn:oasis:names:tc:opendocument:xmlns:datastyle:1.0}"
    fo="{urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0}"
    svg="{urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0}"
    ce="{"+CALCEXT+"}"
    def shape(node,tag,attrs,children=None,text=""):
        require(node.tag==tag and node.attrib==attrs and
                (node.text or "").strip()==text and not (node.tail or "").strip()
                and (children is None or len(node)==children),reason)
    def dimension(raw,low,high):
        require(bool(re.fullmatch(r"[0-9]{1,2}(?:\.[0-9]{1,4})?in",raw))
                and low<=float(raw[:-2])<=high,reason)
    require(known_styles is True,reason)
    shape(root,o+"document-content",{o+"version":"1.4"},4)
    scripts,fonts,auto,body=root
    shape(scripts,o+"scripts",{},0)
    shape(fonts,o+"font-face-decls",{},3)
    for node,name,generic in zip(fonts,
            ("Liberation Sans","Lohit Devanagari","Noto Sans CJK SC"),
            ("swiss","system","system")):
        shape(node,s+"font-face",{s+"name":name,svg+"font-family":"'"+name+"'",
              s+"font-family-generic":generic,s+"font-pitch":"variable"},0)
    shape(auto,o+"automatic-styles",{})
    require(4<=len(auto)<=128,reason)
    definitions={}
    date_styles=set()
    cell_styles={}
    for node in auto:
        name=node.get(s+"name","")
        require(name not in definitions,reason)
        if node.tag==n+"date-style":
            require(bool(re.fullmatch(r"N[1-9][0-9]{0,3}",name)),reason)
            shape(node,n+"date-style",{s+"name":name},5)
            for child,part in zip(node,("year","text","month","text","day")):
                shape(child,n+part,{} if part=="text" else {n+"style":"long"},
                      0,"-" if part=="text" else "")
            date_styles.add(name)
            definitions[name]="date"
            continue
        family=node.get(s+"family","")
        prefixes={"table-column":"co","table-row":"ro","table":"ta","table-cell":"ce"}
        require(family in prefixes and
                bool(re.fullmatch(prefixes[family]+r"[1-9][0-9]{0,3}",name)),reason)
        attrs={s+"name":name,s+"family":family}
        definitions[name]=family
        if family=="table-cell":
            date_name=node.get(s+"data-style-name","")
            shape(node,s+"style",{**attrs,s+"parent-style-name":"Default",
                                  s+"data-style-name":date_name},0)
            cell_styles[name]=date_name
        elif family=="table":
            shape(node,s+"style",{**attrs,s+"master-page-name":"Default"},1)
            shape(node[0],s+"table-properties",{t+"display":"true",
                  s+"writing-mode":"lr-tb"},0)
        elif family=="table-column":
            shape(node,s+"style",attrs,1)
            width=node[0].get(s+"column-width","")
            dimension(width,0.1,20)
            shape(node[0],s+"table-column-properties",{fo+"break-before":"auto",
                  s+"column-width":width},0)
        else:
            shape(node,s+"style",attrs,1)
            height=node[0].get(s+"row-height","")
            dimension(height,0.1,5)
            shape(node[0],s+"table-row-properties",{s+"row-height":height,
                  fo+"break-before":"auto",s+"use-optimal-row-height":"true"},0)
    require(all(v in date_styles for v in cell_styles.values()),reason)
    shape(body,o+"body",{},1)
    sheetroot=body[0]
    shape(sheetroot,o+"spreadsheet",{})
    require(3<=len(sheetroot)<=14,reason)
    shape(sheetroot[0],t+"calculation-settings",{
          t+"automatic-find-labels":"false",t+"use-regular-expressions":"false",
          t+"use-wildcards":"true"},0)
    shape(sheetroot[-1],t+"named-expressions",{},0)
    for table in list(sheetroot)[1:-1]:
        name=table.get(t+"name","")
        ref=table.get(t+"style-name","")
        require(bool(name.strip()) and definitions.get(ref)=="table",reason)
        shape(table,t+"table",{t+"name":name,t+"style-name":ref})
        seen_row=False
        column_defaults=[]
        for row in table:
            ref=row.get(t+"style-name","")
            if row.tag==t+"table-column":
                require(not seen_row and definitions.get(ref)=="table-column",reason)
                default=row.get(t+"default-cell-style-name","")
                require(default=="Default" or default in cell_styles,reason)
                shape(row,t+"table-column",{t+"style-name":ref,
                      t+"default-cell-style-name":default},0)
                column_defaults.append(default)
                require(len(column_defaults)<=64,reason)
                continue
            seen_row=True
            require(definitions.get(ref)=="table-row",reason)
            shape(row,t+"table-row",{t+"style-name":ref})
            require(0<len(column_defaults)==len(row),reason)
            for column,cell in enumerate(row):
                kind=cell.get(o+"value-type")
                require(cell.tag==t+"table-cell" and
                        not (cell.text or "").strip() and not (cell.tail or "").strip(),reason)
                attrs={o+"value-type":kind,ce+"value-type":kind}
                # Explicit cell style overrides the column default. Both
                # must have passed the same closed, visible style graph.
                # No generic inheritance or arbitrary number formats.
                inherited=column_defaults[column]
                explicit=cell.get(t+"style-name")
                effective=inherited if explicit is None else explicit
                if explicit is not None:
                    require(explicit=="Default" or explicit in cell_styles,reason)
                    attrs[t+"style-name"]=explicit
                if kind=="date":
                    require(effective in cell_styles,reason)
                    attrs[o+"date-value"]=cell.get(o+"date-value","")
                else:
                    require(kind=="string" and effective=="Default",reason)
                require(cell.attrib==attrs and len(cell)==1,reason)
                paragraph=cell[0]
                require(paragraph.tag=="{urn:oasis:names:tc:opendocument:xmlns:text:1.0}p"
                        and not paragraph.attrib and len(paragraph)==0 and
                        not (paragraph.tail or "").strip(),reason)
        require(seen_row,reason)


def preflight(body,kind):
    """Aggregate only; run inside the future isolated worker before reading."""
    try:
        facts=envelope.preflight(body,kind)
        budget={"elements":0,"namespaces":0}
        with zipfile.ZipFile(io.BytesIO(body),"r",allowZip64=False) as archive:
            names=set(archive.namelist())
            relationships=0
            if kind=="xlsx":
                parts={name:xlsx_part(name) for name in names}
                require(any(p[0]=="worksheet" for p in parts.values()))
                for path,(category,root,_) in sorted(parts.items()):
                    meta=category in {"types","root_rels","workbook_rels"}
                    attrs,nodes=parse_xml(archive.read(path),root,XLSX_NAMESPACES,budget,meta)
                    if meta:
                        require(not attrs)
                    if category=="types":
                        type_gate(nodes,parts)
                    elif category in {"root_rels","workbook_rels"}:
                        relationships+=relationship_gate(nodes,category,parts)
            else:
                require(names<={"mimetype",ODS_THUMBNAIL}|set(ODF_PARTS)|envelope.ODS_EMPTY_DIRECTORIES,
                        "spreadsheet_xml_member")
                known_styles=False
                # ZIP preflight already checked that these exact directory
                # entries are empty, stored, and not links.
                for path in sorted(names-{"mimetype"}-envelope.ODS_EMPTY_DIRECTORIES):
                    if path==ODS_THUMBNAIL:
                        info=archive.getinfo(path)
                        require(info.compress_type==zipfile.ZIP_STORED and
                                info.file_size<=131072,"spreadsheet_xml_thumbnail")
                        thumbnail_gate(archive.read(path))
                        continue
                    if path=="styles.xml":
                        known_styles=styles_gate(archive.read(path),budget)
                        continue
                    if path in {"settings.xml","meta.xml"}:
                        # Validate after the content style graph has passed.
                        continue
                    if path=="manifest.rdf":
                        rdf_gate(archive.read(path),names,budget)
                        continue
                    meta=path=="META-INF/manifest.xml"
                    attrs,nodes=parse_xml(archive.read(path),ODF_PARTS[path],ODF_NAMESPACES,budget,meta)
                    if meta:
                        require(set(attrs)<={M+"|version"})
                        manifest_gate(nodes,names)
                document=ET.fromstring(archive.read("content.xml"))
                if document.get("{"+O+"}version")=="1.4":
                    automatic_styles_gate(document,known_styles)
                else:
                    require(not any("{"+CALCEXT+"}value-type" in node.attrib
                                    for node in document.iter()),"spreadsheet_xml_active")
                if "meta.xml" in names:
                    ods_metadata_gate(archive.read("meta.xml"),document,budget)
                if "settings.xml" in names:
                    settings_gate(archive.read("settings.xml"),archive.read("content.xml"),budget)
        return {**facts,"xmlPreflightOnly":True,"xmlElementCount":budget["elements"],
                "relationshipCount":relationships,"publicationAllowed":False}
    except (Held,envelope.Held):
        raise
    except (expat.ExpatError,ET.ParseError,UnicodeError,zipfile.BadZipFile,ValueError,TypeError,
            KeyError,OverflowError,RuntimeError):
        raise Held("spreadsheet_xml_malformed") from None
