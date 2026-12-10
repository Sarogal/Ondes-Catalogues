"""Conservative ZIP container preflight for spreadsheet fixtures.

This checks the envelope, not XML semantics, manifest authority or workbook
safety. No extraction to disk, XML parse, network, or workbook engine. Not
wired to MIME; the eventual native worker must run inside existing isolation.
"""
import io
import re
import stat
import struct
import zipfile
import zlib

MAX_BYTES=384_000
MAX_ENTRIES=128
MAX_ENTRY_BYTES=2_000_000
MAX_TOTAL_BYTES=8_000_000
MAX_RATIO=100
MAX_PATH=180
ODS_MIME=b"application/vnd.oasis.opendocument.spreadsheet"
XLSX_REQUIRED={"[Content_Types].xml","_rels/.rels","xl/workbook.xml",
               "xl/_rels/workbook.xml.rels"}
ODS_REQUIRED={"mimetype","content.xml","META-INF/manifest.xml"}
# Exact empty directory entries emitted by the observed LibreOffice exporter.
ODS_EMPTY_DIRECTORIES=frozenset("Configurations2/"+name+"/" for name in
    ("toolpanel","floater","statusbar","toolbar","progressbar","popupmenu","menubar"))
ODS_DESCRIPTOR_MEMBERS={"styles.xml","manifest.rdf","content.xml","meta.xml",
                        "settings.xml","META-INF/manifest.xml"}
SEGMENT=re.compile(r"[A-Za-z0-9_.\[\]-]+")
ACTIVE_SEGMENTS={"activex","externallinks","embeddings","macrosheets",
                 "dialogsheets","querytables","customui","basic","scripts",
                 "objectreplacements","connections.xml","vbaproject.bin",
                 "vbaprojectsignature.bin","vbadata.xml"}


class Held(ValueError):
    """Fixed diagnostic only; never includes archive data or member names."""


def require(ok,reason="spreadsheet_zip_malformed"):
    if not ok:
        raise Held(reason)


def path_guard(info,kind="xlsx"):
    name=info.orig_filename
    require(name==info.filename and name.isascii() and 0<len(name)<=MAX_PATH,
            "spreadsheet_zip_path")
    if kind=="ods" and name in ODS_EMPTY_DIRECTORIES:
        require(info.is_dir() and info.compress_type==zipfile.ZIP_STORED and
                info.CRC==info.file_size==info.compress_size==0 and
                info.flag_bits&~0x800==0 and
                (info.create_system!=3 or
                 stat.S_IFMT(info.external_attr>>16) in {0,stat.S_IFDIR}),
                "spreadsheet_zip_path")
        return name
    # Nothing else in the UI configuration tree is in this profile.
    if kind=="ods":
        require(name.split("/",1)[0].casefold()!="configurations2",
                "spreadsheet_zip_path")
    segments=name.split("/")
    require(all(SEGMENT.fullmatch(s) and s not in {".",".."} and
                not s.endswith(".") for s in segments),"spreadsheet_zip_path")
    require(not info.is_dir() and not info.external_attr&0x10,
            "spreadsheet_zip_path")
    if info.create_system==3:
        kind=stat.S_IFMT(info.external_attr>>16)
        require(kind in {0,stat.S_IFREG},"spreadsheet_zip_path")
    lower=[s.casefold() for s in segments]
    require(not any(s in ACTIVE_SEGMENTS or s.endswith((".bin",".exe",".dll",".vba",
                                                          ".js",".jar",".class"))
                    for s in lower),"spreadsheet_zip_active_member")
    return name


def end_record(body):
    # This first profile intentionally excludes ZIP64, split archives,
    # archive comments, prefixes, and trailing data.
    require(type(body) is bytes and 22<=len(body)<=MAX_BYTES,"spreadsheet_zip_size")
    sig,disk,cd_disk,disk_count,count,size,offset,comment=struct.unpack(
        "<4s4H2LH",body[-22:])
    require(sig==b"PK\x05\x06" and disk==cd_disk==comment==0 and
            disk_count==count and 0<count<=MAX_ENTRIES and
            size>=46*count and offset>0 and offset+size==len(body)-22,
            "spreadsheet_zip_directory")
    return count,size,offset


def check_payload(body,info,central_start,*,allow_descriptor=False):
    start=info.header_offset
    require(0<=start and start+30<=central_start)
    fields=struct.unpack_from("<4s5H3L2H",body,start)
    sig,version,flags,method,_,_,crc,compressed,expanded,name_size,extra_size=fields
    require(sig==b"PK\x03\x04" and version==info.extract_version and
            flags==info.flag_bits and method==info.compress_type and
            extra_size==0)
    descriptor=bool(flags&8)
    if descriptor:
        # Only the observed streaming profile: deflate, zero local
        # CRC/sizes, signed 32-bit descriptor immediately after payload.
        require(allow_descriptor and method==zipfile.ZIP_DEFLATED and
                crc==compressed==expanded==0,"spreadsheet_zip_descriptor")
    else:
        require((crc,compressed,expanded)==
                (info.CRC,info.compress_size,info.file_size))
    crc,compressed,expanded=info.CRC,info.compress_size,info.file_size
    data_start=start+30+name_size
    end=data_start+compressed
    require(data_start<=end<=central_start and
            body[start+30:data_start]==info.filename.encode("ascii"))
    payload=body[data_start:end]
    if method==zipfile.ZIP_STORED:
        require(compressed==expanded)
        data=payload
    else:
        # Never rely solely on claimed sizes or ZipExtFile's truncation to
        # file_size. Bound the raw inflate itself and require exact stream end.
        decoder=zlib.decompressobj(-15)
        data=decoder.decompress(payload,expanded+1)
        require(len(data)==expanded and decoder.eof and
                not decoder.unconsumed_tail and not decoder.unused_data,
                "spreadsheet_zip_inflate")
    require(len(data)==expanded and (zlib.crc32(data)&0xffffffff)==crc,
            "spreadsheet_zip_integrity")
    if info.filename=="mimetype":
        require(method==zipfile.ZIP_STORED and start==0 and data==ODS_MIME,
                "spreadsheet_zip_format")
    if descriptor:
        require(end+16<=central_start,"spreadsheet_zip_descriptor")
        require(struct.unpack_from("<4s3L",body,end)==
                (b"PK\x07\x08",crc,compressed,expanded),
                "spreadsheet_zip_descriptor")
        end+=16
    return end


def preflight(body,kind):
    """Return bounded aggregate facts or raise Held. No member data returned."""
    try:
        require(kind in {"xlsx","ods"},"spreadsheet_zip_format")
        count,cd_size,cd_start=end_record(body)
        with zipfile.ZipFile(io.BytesIO(body),"r",allowZip64=False) as archive:
            entries=archive.infolist()
            require(len(entries)==count and archive.start_dir==cd_start and
                    not archive.comment,"spreadsheet_zip_directory")
            names=set()
            folded=set()
            expanded_total=0
            central_bytes=0
            for info in entries:
                name=path_guard(info,kind)
                require(name.casefold() not in folded,"spreadsheet_zip_duplicate")
                names.add(name)
                folded.add(name.casefold())
                allow_descriptor=kind=="xlsx" or name in ODS_DESCRIPTOR_MEMBERS
                allowed_flags=0x808 if allow_descriptor else 0x800
                require(info.flag_bits&~allowed_flags==0 and
                        info.compress_type in {zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED} and
                        info.extract_version<=20 and info.volume==0 and
                        not info.extra and not info.comment,
                        "spreadsheet_zip_unsupported")
                central_bytes+=46+len(name)
                require(0<=info.file_size<=MAX_ENTRY_BYTES and
                        0<=info.compress_size<=MAX_BYTES and
                        info.file_size<=MAX_RATIO*max(1,info.compress_size),
                        "spreadsheet_zip_expansion")
                expanded_total+=info.file_size
                require(expanded_total<=MAX_TOTAL_BYTES,"spreadsheet_zip_expansion")
            require(central_bytes==cd_size,"spreadsheet_zip_directory")
            if kind=="xlsx":
                require(XLSX_REQUIRED<=names and "mimetype" not in folded and
                        "content.xml" not in folded,"spreadsheet_zip_format")
            else:
                require(ODS_REQUIRED<=names and not any(n.startswith("xl/") for n in folded)
                        and "[content_types].xml" not in folded,"spreadsheet_zip_format")
            cursor=0
            for info in sorted(entries,key=lambda i:i.header_offset):
                require(info.header_offset==cursor,"spreadsheet_zip_layout")
                cursor=check_payload(body,info,cd_start,allow_descriptor=(
                    kind=="xlsx" or info.filename in ODS_DESCRIPTOR_MEMBERS))
            require(cursor==cd_start,"spreadsheet_zip_layout")
        return {"format":kind,"memberCount":count,"expandedBytes":expanded_total,
                "containerPreflightOnly":True,"publicationAllowed":False}
    except Held:
        raise
    except (zipfile.BadZipFile,zipfile.LargeZipFile,struct.error,zlib.error,
            UnicodeError,ValueError,TypeError,OverflowError,RuntimeError,NotImplementedError):
        raise Held("spreadsheet_zip_malformed") from None
